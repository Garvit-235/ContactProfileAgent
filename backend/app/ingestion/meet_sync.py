"""Poll Calendar for accessible Google Meet transcript attachments."""

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx

from app.agent.queue import refresh_queue
from app.api.routes_gmail import MEET_SCOPES, access_token, token_path
from app.api.routes_transcripts import parse_transcript
from app.db import db_session
from app.ingestion.events import ingest_transcript_event

logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 300
LOOKBACK_DAYS = 30


async def sync_meet_transcripts(user_id: str) -> int:
    """Import new transcript documents on recent Meet events with known invitees."""
    token = await access_token(user_id)
    with db_session() as conn:
        contacts = {row['email'].lower(): row['id'] for row in conn.execute('SELECT id, email FROM contacts')}
    now = datetime.now(timezone.utc)
    params = {'timeMin': (now - timedelta(days=LOOKBACK_DAYS)).isoformat(), 'timeMax': now.isoformat(),
              'singleEvents': 'true', 'maxResults': 250}
    imported = 0
    async with httpx.AsyncClient(timeout=30, headers={'Authorization': 'Bearer ' + token}) as client:
        while True:
            response = await client.get('https://www.googleapis.com/calendar/v3/calendars/primary/events', params=params)
            response.raise_for_status()
            data = response.json()
            for event in data.get('items', []):
                if event.get('status') == 'cancelled' or not (event.get('hangoutLink', '').startswith('https://meet.google.com/') or event.get('conferenceData', {}).get('conferenceSolution', {}).get('key', {}).get('type') == 'hangoutsMeet'):
                    continue
                matched = {contacts[a['email'].lower()] for a in event.get('attendees', []) if a.get('email', '').lower() in contacts and a.get('responseStatus') != 'declined'}
                if not matched:
                    continue
                for attachment in event.get('attachments', []):
                    file_id = attachment.get('fileId')
                    if not file_id or attachment.get('mimeType') != 'application/vnd.google-apps.document' or 'transcript' not in attachment.get('title', '').lower():
                        continue
                    missing = []
                    with db_session() as conn:
                        for contact_id in matched:
                            digest = hashlib.sha256(f'{user_id}:{contact_id}:{file_id}'.encode()).hexdigest()
                            meeting_id = 'meet_' + digest
                            if not conn.execute('SELECT 1 FROM meetings WHERE id = ?', (meeting_id,)).fetchone():
                                missing.append((contact_id, meeting_id))
                    if not missing:
                        continue
                    response = await client.get(f'https://www.googleapis.com/drive/v3/files/{file_id}/export', params={'mimeType': 'text/plain'})
                    if response.status_code in (403, 404):
                        logger.info('Meet transcript is unavailable to user %s', user_id)
                        continue
                    response.raise_for_status()
                    turns = parse_transcript(response.text)
                    if not turns:
                        continue
                    for contact_id, meeting_id in missing:
                        ingest_transcript_event(contact_id, {'id': meeting_id, 'title': event.get('summary') or 'Google Meet',
                            'startedAt': event.get('start', {}).get('dateTime') or event.get('start', {}).get('date') or now.isoformat(),
                            'attendees': [a.get('email', '') for a in event.get('attendees', [])], 'ownerUserIds': [user_id]}, turns)
                        refresh_queue.enqueue_debounced(contact_id)
                        imported += 1
            page = data.get('nextPageToken')
            if not page:
                break
            params['pageToken'] = page
    return imported


async def poll_meet_transcripts() -> None:
    """Poll while the local backend is running; retry transient failures next cycle."""
    while True:
        with db_session() as conn:
            users = [row['id'] for row in conn.execute('SELECT id FROM users')]
        for user_id in users:
            try:
                token = json.loads(token_path(user_id).read_text())
                if MEET_SCOPES.issubset(set(token.get('scope', '').split())):
                    await sync_meet_transcripts(user_id)
            except FileNotFoundError:
                continue
            except Exception:
                logger.exception('Google Meet transcript sync failed for user %s', user_id)
        await asyncio.sleep(INTERVAL_SECONDS)
