import asyncio
from fastapi.testclient import TestClient
from app.config import settings
from app.db import db_session, init_db
from app.ingestion import meet_sync
from app.main import app

class Response:
    def __init__(self, data=None, text=''):
        self.data, self.text, self.status_code = data, text, 200
    def raise_for_status(self): pass
    def json(self): return self.data

class GoogleClient:
    def __init__(self, **kwargs): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def get(self, url, params=None):
        if 'calendar/v3' in url:
            return Response({'items': [{'summary': 'Discovery', 'hangoutLink': 'https://meet.google.com/abc', 'start': {'dateTime': '2026-12-01T12:00:00Z'}, 'attendees': [{'email': 'person@example.com'}], 'attachments': [{'fileId': 'file1', 'title': 'Discovery - Transcript', 'mimeType': 'application/vnd.google-apps.document'}, {'fileId': 'notes', 'title': 'Meeting notes', 'mimeType': 'application/vnd.google-apps.document'}]}]})
        return Response(text='Person: Launch is in June.')

def test_import_and_deduplicate(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'database_path', str(tmp_path / 'test.db'))
    init_db()
    client = TestClient(app)
    user = client.post('/api/users', json={'name': 'Owner', 'email': 'owner@example.com'}).json()
    contact = client.post('/api/contacts', json={'name': 'Person', 'email': 'person@example.com'}).json()
    async def token(_): return 'token'
    monkeypatch.setattr(meet_sync, 'access_token', token)
    monkeypatch.setattr(meet_sync.httpx, 'AsyncClient', GoogleClient)
    queued = []
    monkeypatch.setattr(meet_sync.refresh_queue, 'enqueue_debounced', queued.append)
    assert asyncio.run(meet_sync.sync_meet_transcripts(user['id'])) == 1
    assert asyncio.run(meet_sync.sync_meet_transcripts(user['id'])) == 0
    assert queued == [contact['id']]
    with db_session() as conn:
        row = conn.execute('SELECT * FROM meetings').fetchone()
        assert row['contact_id'] == contact['id']
        assert user['id'] in row['owner_user_ids_json']
        assert conn.execute('SELECT text FROM meeting_transcripts').fetchone()['text'] == 'Launch is in June.'
