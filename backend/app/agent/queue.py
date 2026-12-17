"""Per-contact async refresh queue with debouncing and sequential locking."""

import asyncio
import logging
from pathlib import Path
from typing import Callable

from app.agent.pipeline import RefreshResult, refresh_contact_profile
from app.db import db_session
from app.llm import get_llm_provider
from app.llm.base import LLMError, LLMProvider

logger = logging.getLogger(__name__)


class ContactRefreshQueue:
    """Serializes profile refreshes per contact and coalesces rapid bursts."""

    def __init__(self, debounce_seconds: float = 0.2) -> None:
        self.debounce_seconds = debounce_seconds
        self._locks: dict[str, asyncio.Lock] = {}
        self._pending_tasks: dict[str, asyncio.Task[None]] = {}
        self.simulate_next_failure: bool = False

    def _get_lock(self, contact_id: str) -> asyncio.Lock:
        if contact_id not in self._locks:
            self._locks[contact_id] = asyncio.Lock()
        return self._locks[contact_id]

    def _resolve_provider(
        self, provider_factory: Callable[[], LLMProvider] | None = None
    ) -> LLMProvider:
        if self.simulate_next_failure:
            self.simulate_next_failure = False
            raise LLMError("Simulated LLM outage (demo failure mode enabled).")
        return provider_factory() if provider_factory else get_llm_provider()

    async def run_refresh_now(
        self,
        contact_id: str,
        *,
        provider: LLMProvider | None = None,
        db_path: Path | None = None,
    ) -> RefreshResult:
        """Run a full refresh immediately, serialized by the contact's lock."""
        lock = self._get_lock(contact_id)
        async with lock:
            if self.simulate_next_failure:
                self.simulate_next_failure = False
                err_msg = "Simulated LLM outage (demo failure mode enabled)."
                with db_session(db_path) as conn:
                    conn.execute(
                        "UPDATE contact_profiles SET status = 'error', last_error = ? WHERE contact_id = ?;",
                        (err_msg, contact_id),
                    )
                raise LLMError(err_msg)

            active_provider = provider or get_llm_provider()
            return await refresh_contact_profile(
                contact_id, active_provider, db_path=db_path
            )

    def enqueue_debounced(
        self,
        contact_id: str,
        *,
        provider_factory: Callable[[], LLMProvider] | None = None,
        db_path: Path | None = None,
    ) -> None:
        """Schedule a debounced background refresh; rapid back-to-back calls coalesce."""
        existing = self._pending_tasks.get(contact_id)
        if existing and not existing.done():
            existing.cancel()

        async def _worker() -> None:
            try:
                await asyncio.sleep(self.debounce_seconds)
                lock = self._get_lock(contact_id)
                async with lock:
                    active_provider = self._resolve_provider(provider_factory)
                    await refresh_contact_profile(
                        contact_id, active_provider, db_path=db_path
                    )
            except asyncio.CancelledError:
                # Replaced by a newer debounced update for the same contact
                return
            except Exception as exc:
                logger.warning("Background refresh failed for %s: %s", contact_id, exc)
                with db_session(db_path) as conn:
                    conn.execute(
                        "UPDATE contact_profiles SET status = 'error', last_error = ? WHERE contact_id = ?;",
                        (str(exc), contact_id),
                    )

        self._pending_tasks[contact_id] = asyncio.create_task(_worker())

    async def drain(self) -> None:
        """Await any currently queued background refresh tasks (useful for tests/shutdown)."""
        tasks = [t for t in self._pending_tasks.values() if not t.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


refresh_queue = ContactRefreshQueue()
