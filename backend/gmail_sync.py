"""Connect a local Gmail account and import messages for one contact.

Run from backend/: python gmail_sync.py --email person@example.com --name 'Person'
"""
import argparse
import base64
import json
import os
import uuid
from datetime import datetime, timezone
from email.utils import getaddresses, parseaddr
from pathlib import Path

from app.db import db_session, init_db
from app.ingestion.events import ingest_email_event

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
ROOT = Path(__file__).resolve().parent


def text_body(part):
    """Find inline plain text without downloading attachments."""
    if part.get('filename') or part.get('body', {}).get('attachmentId'):
        return ''
    if part.get('mimeType') == 'text/plain':
        data = part.get('body', {}).get('data', '')
        return base64.urlsafe_b64decode(data + '=' * (-len(data) % 4)).decode('utf-8', errors='replace')
    return '\n'.join(filter(None, (text_body(child) for child in part.get('parts', []))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--email', required=True, help='Contact email address')
    parser.add_argument('--name', required=True, help='Contact name')
    parser.add_argument('--user-email', required=True, help='Email address of the local user who owns this mailbox')
    parser.add_argument('--company', default='Unknown')
    parser.add_argument('--title', default='Contact')
    parser.add_argument('--limit', type=int, default=20, choices=range(1, 101), metavar='1-100')
    args = parser.parse_args()
    address = args.email.strip().lower()
    if parseaddr(address)[1] != address or '@' not in address or any(c in address for c in ' "\n\r'):
        parser.error('Provide a valid contact email address.')

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    client = ROOT / 'gmail_credentials.json'
    token = ROOT / 'gmail_token.json'
    credentials = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if not credentials or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            if not client.exists():
                parser.error('Missing backend/gmail_credentials.json. See GMAIL_SETUP.md.')
            credentials = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES).run_local_server(port=0)
        fd = os.open(token, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(credentials.to_json())
    service = build('gmail', 'v1', credentials=credentials, cache_discovery=False)
    mailbox = service.users().getProfile(userId='me').execute()['emailAddress'].lower()
    if mailbox != args.user_email.strip().lower():
        raise SystemExit('The connected Gmail account does not match --user-email.')
    messages = service.users().messages().list(userId='me', q=f'{{from:{address} to:{address} cc:{address}}}', maxResults=args.limit).execute().get('messages', [])
    init_db()
    with db_session() as conn:
        rows = conn.execute('SELECT id FROM contacts WHERE lower(email) = ?', (address,)).fetchall()
        if len(rows) > 1:
            raise SystemExit('Multiple contacts have this email; resolve duplicates before importing.')
        contact_id = rows[0]['id'] if rows else 'contact_' + uuid.uuid4().hex[:12]
        if not rows:
            conn.execute('INSERT INTO contacts (id, name, email, company, title) VALUES (?, ?, ?, ?, ?)', (contact_id, args.name, address, args.company, args.title))
        owner = conn.execute('SELECT id FROM users WHERE lower(email) = ?', (mailbox,)).fetchone()
        if owner is None:
            raise SystemExit('No matching local user found. Add the Gmail account as a user in the app first.')
        owner_id = owner['id']
    imported = 0
    for item in messages:
        msg = service.users().messages().get(userId='me', id=item['id'], format='full').execute()
        payload = msg.get('payload', {})
        headers = {h['name'].lower(): h['value'] for h in payload.get('headers', [])}
        participants = getaddresses([headers.get(k, '') for k in ('from', 'to', 'cc')])
        if address not in {email.lower() for _, email in participants}:
            continue
        body = text_body(payload).strip()
        if not body:
            continue
        from_name, from_email = parseaddr(headers.get('from', ''))
        sent = datetime.fromtimestamp(int(msg['internalDate']) / 1000, timezone.utc).isoformat()
        ingest_email_event(contact_id, {'rfcMessageId': headers.get('message-id') or f'<gmail-{item["id"]}@local>', 'threadId': msg.get('threadId'), 'gmailId': item['id'], 'fromEmail': from_email, 'fromName': from_name or from_email, 'toEmails': [e for _, e in getaddresses([headers.get('to', '')])], 'ccEmails': [e for _, e in getaddresses([headers.get('cc', '')])], 'subject': headers.get('subject', '(no subject)'), 'bodyText': body, 'sentAt': sent, 'isInbound': from_email.lower() != mailbox}, [owner_id])
        imported += 1
    print(f'Imported or already present: {imported} messages for {args.name} ({address}).')
    print('Open the contact in the app and click Refresh profile.')


if __name__ == '__main__':
    main()
