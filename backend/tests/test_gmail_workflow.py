import base64
import json
from urllib.parse import parse_qs, urlparse
from fastapi.testclient import TestClient
from app.config import settings
from app.db import init_db, db_session
from app.main import app
from app.api import routes_gmail

class Response:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data

class GoogleClient:
    def __init__(self, *args, **kwargs): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def post(self, url, data):
        return Response({'access_token': 'access', 'refresh_token': 'refresh', 'expires_in': 3600})
    async def get(self, url, **kwargs):
        if url.endswith('/profile'): return Response({'emailAddress': 'owner@gmail.com'})
        if url.endswith('/messages'): return Response({'messages': [{'id': 'message1'}]})
        return Response({'id': 'message1', 'threadId': 'thread1', 'internalDate': '1700000000000', 'payload': {'mimeType': 'text/plain', 'body': {'data': base64.urlsafe_b64encode(b'We plan a launch in June.').decode()}, 'headers': [{'name': 'From', 'value': 'Contact <person@example.com>'}, {'name': 'To', 'value': 'owner@gmail.com'}, {'name': 'Subject', 'value': 'Plans'}, {'name': 'Message-ID', 'value': '<one@example.com>'}]}})

def test_gmail_connect_sync_and_deduplicate(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'database_path', str(tmp_path / 'test.db'))
    monkeypatch.setattr(routes_gmail, 'ROOT', tmp_path)
    monkeypatch.setattr(routes_gmail, 'TOKEN_DIR', tmp_path / 'tokens')
    monkeypatch.setattr(routes_gmail.httpx, 'AsyncClient', GoogleClient)
    queued = []
    monkeypatch.setattr(routes_gmail.refresh_queue, 'enqueue_debounced', queued.append)
    (tmp_path / 'gmail_credentials.json').write_text(json.dumps({'web': {'client_id': 'id', 'client_secret': 'secret'}}))
    init_db()
    client = TestClient(app)
    user = client.post('/api/users', json={'name': 'Owner', 'email': 'owner@gmail.com'}).json()
    contact = client.post('/api/contacts', json={'name': 'Contact', 'email': 'person@example.com'}).json()
    assert client.post('/api/contacts', json={'name': 'Again', 'email': 'PERSON@example.com'}).status_code == 409
    assert client.post(f'/api/gmail/contacts/{contact["id"]}/sync', json={'user_id': user['id']}).status_code == 400
    auth = client.post(f'/api/gmail/connect/{user["id"]}').json()
    state = parse_qs(urlparse(auth['authorization_url']).query)['state'][0]
    assert client.get('/api/gmail/callback', params={'state': state, 'code': 'code'}, follow_redirects=False).status_code == 307
    assert client.get(f'/api/gmail/status/{user["id"]}').json()['connected']
    for _ in range(2):
        response = client.post(f'/api/gmail/contacts/{contact["id"]}/sync', json={'user_id': user['id']})
        assert response.status_code == 200
        assert response.json()['processed'] == 1
    with db_session() as conn:
        assert conn.execute('SELECT count(*) FROM emails').fetchone()[0] == 1
        assert conn.execute('SELECT user_id FROM email_mailboxes').fetchone()[0] == user['id']
    assert queued == [contact['id'], contact['id']]
    assert client.delete(f'/api/gmail/connection/{user["id"]}').status_code == 200
    assert not client.get(f'/api/gmail/status/{user["id"]}').json()['connected']
