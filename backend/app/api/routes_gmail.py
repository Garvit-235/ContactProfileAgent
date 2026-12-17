"""Local-demo Gmail OAuth and explicit per-contact synchronization."""
import base64
import hashlib
import json
import os
import secrets
import time
from datetime import datetime, timezone
from email.utils import getaddresses, parseaddr
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.agent.queue import refresh_queue
from app.config import settings
from app.db import db_session
from app.ingestion.events import ingest_email_event
from gmail_sync import text_body

router = APIRouter(prefix='/api/gmail', tags=['gmail'])
ROOT = Path(__file__).resolve().parents[2]
TOKEN_DIR = ROOT / 'gmail_tokens'
REDIRECT = 'http://localhost:8000/api/gmail/callback'
SCOPE = 'https://www.googleapis.com/auth/gmail.readonly'
MEET_SCOPES = {'https://www.googleapis.com/auth/calendar.events.readonly', 'https://www.googleapis.com/auth/drive.meet.readonly'}
# OAuth requests are short lived and intentionally lost on backend restart.
pending: dict[str, tuple[str, str, float]] = {}


class SyncRequest(BaseModel):
    user_id: str


def user_row(user_id):
    with db_session() as conn:
        row = conn.execute('SELECT id, email FROM users WHERE id = ?', (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'User not found.')
    return dict(row)


def token_path(user_id):
    # Use a digest, not user-provided path components.
    return TOKEN_DIR / (hashlib.sha256(user_id.encode()).hexdigest() + '.json')


def client_config():
    try:
        data = json.loads((ROOT / 'gmail_credentials.json').read_text())
        client = data.get('web') or data['installed']
        return client['client_id'], client.get('client_secret', '')
    except (OSError, ValueError, KeyError):
        raise HTTPException(400, 'Add a Google OAuth client JSON as backend/gmail_credentials.json; see GMAIL_SETUP.md.')


def save_token(user_id, token):
    TOKEN_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = token_path(user_id)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(token, f)


async def access_token(user_id):
    path = token_path(user_id)
    if not path.exists():
        raise HTTPException(400, 'Connect Gmail for this user first.')
    try:
        token = json.loads(path.read_text())
        if token.get('expires_at', 0) <= time.time() + 60:
            client_id, secret = client_config()
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post('https://oauth2.googleapis.com/token', data={'client_id': client_id, 'client_secret': secret, 'refresh_token': token['refresh_token'], 'grant_type': 'refresh_token'})
                response.raise_for_status()
                updated = response.json()
            token.update(updated)
            token['expires_at'] = time.time() + updated.get('expires_in', 3600)
            save_token(user_id, token)
        return token['access_token']
    except (ValueError, KeyError, httpx.HTTPError):
        raise HTTPException(400, 'Gmail authorization expired or was revoked. Connect Gmail again.')


@router.get('/status/{user_id}')
def status(user_id: str):
    user_row(user_id)
    path = token_path(user_id)
    try:
        scopes = set(json.loads(path.read_text()).get('scope', '').split())
    except (OSError, ValueError):
        scopes = set()
    return {'connected': path.exists(), 'meet_sync_enabled': MEET_SCOPES.issubset(scopes)}


@router.post('/connect/{user_id}')
def connect(user_id: str):
    from urllib.parse import urlencode
    user = user_row(user_id)
    client_id, _ = client_config()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    now = time.time()
    for key, value in list(pending.items()):
        if value[2] < now:
            pending.pop(key, None)
    pending[state] = (user_id, verifier, now + 600)
    query = urlencode({'client_id': client_id, 'redirect_uri': REDIRECT, 'response_type': 'code', 'scope': ' '.join([SCOPE, *sorted(MEET_SCOPES)]), 'access_type': 'offline', 'prompt': 'consent', 'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256', 'login_hint': user['email']})
    return {'authorization_url': 'https://accounts.google.com/o/oauth2/v2/auth?' + query}


@router.get('/callback')
async def callback(state: str = '', code: str = '', error: str = ''):
    entry = pending.pop(state, None)
    if not entry or entry[2] < time.time():
        raise HTTPException(400, 'Authorization request expired. Please try connecting again.')
    user_id, verifier, _ = entry
    if error or not code:
        return RedirectResponse(settings.frontend_origin + '/?gmail=cancelled')
    client_id, secret = client_config()
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post('https://oauth2.googleapis.com/token', data={'client_id': client_id, 'client_secret': secret, 'code': code, 'code_verifier': verifier, 'grant_type': 'authorization_code', 'redirect_uri': REDIRECT})
            response.raise_for_status()
            token = response.json()
            response = await client.get('https://gmail.googleapis.com/gmail/v1/users/me/profile', headers={'Authorization': 'Bearer ' + token['access_token']})
            response.raise_for_status()
            mailbox = response.json()['emailAddress'].lower()
        if mailbox != user_row(user_id)['email'].lower():
            return RedirectResponse(settings.frontend_origin + '/?gmail=mismatch')
        if not token.get('refresh_token'):
            raise HTTPException(400, 'Google did not return a refresh token. Revoke access and reconnect.')
        token['expires_at'] = time.time() + token.get('expires_in', 3600)
        save_token(user_id, token)
    except (httpx.HTTPError, KeyError):
        raise HTTPException(502, 'Google authorization failed. Please try again.')
    return RedirectResponse(settings.frontend_origin + '/?gmail=connected&user=' + user_id)


@router.delete('/connection/{user_id}')
def disconnect(user_id: str):
    user_row(user_id)
    token_path(user_id).unlink(missing_ok=True)
    return {'disconnected': True}


@router.post('/contacts/{contact_id}/sync')
async def sync(contact_id: str, payload: SyncRequest):
    user = user_row(payload.user_id)
    with db_session() as conn:
        contact = conn.execute('SELECT email FROM contacts WHERE id = ?', (contact_id,)).fetchone()
    if not contact:
        raise HTTPException(404, 'Contact not found.')
    address = contact['email'].lower()
    token = await access_token(user['id'])
    headers = {'Authorization': 'Bearer ' + token}
    base = 'https://gmail.googleapis.com/gmail/v1/users/me'
    imported = 0
    skipped = 0
    try:
        async with httpx.AsyncClient(timeout=30, headers=headers) as client:
            profile = await client.get(base + '/profile')
            profile.raise_for_status()
            if profile.json()['emailAddress'].lower() != user['email'].lower():
                raise HTTPException(400, 'Connected Gmail account does not match the selected user.')
            response = await client.get(base + '/messages', params={'q': f'{{from:{address} to:{address} cc:{address}}}', 'maxResults': 50})
            response.raise_for_status()
            for item in response.json().get('messages', []):
                response = await client.get(base + '/messages/' + item['id'], params={'format': 'full'})
                response.raise_for_status()
                msg = response.json()
                part = msg.get('payload', {})
                h = {x['name'].lower(): x['value'] for x in part.get('headers', [])}
                if address not in {e.lower() for _, e in getaddresses([h.get(k, '') for k in ('from', 'to', 'cc')])}:
                    skipped += 1
                    continue
                body = text_body(part).strip()
                if not body:
                    skipped += 1
                    continue
                name, sender = parseaddr(h.get('from', ''))
                ingest_email_event(contact_id, {'rfcMessageId': h.get('message-id') or f'<gmail-{item["id"]}@local>', 'threadId': msg.get('threadId'), 'gmailId': item['id'], 'fromEmail': sender, 'fromName': name or sender, 'toEmails': [e for _, e in getaddresses([h.get('to', '')])], 'ccEmails': [e for _, e in getaddresses([h.get('cc', '')])], 'subject': h.get('subject', '(no subject)'), 'bodyText': body, 'sentAt': datetime.fromtimestamp(int(msg['internalDate']) / 1000, timezone.utc).isoformat(), 'isInbound': sender.lower() != user['email'].lower()}, [user['id']])
                imported += 1
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(502, 'Gmail sync failed. Some messages may already have been imported; you can retry.')
    if imported:
        refresh_queue.enqueue_debounced(contact_id)
    return {'processed': imported, 'skipped': skipped, 'refresh_queued': bool(imported)}
