from fastapi.testclient import TestClient

from app.api import routes_transcripts
from app.config import settings
from app.db import db_session, init_db
from app.main import app


def test_transcript_upload_stores_evidence_and_queues_refresh(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'database_path', str(tmp_path / 'test.db'))
    queued = []
    monkeypatch.setattr(routes_transcripts.refresh_queue, 'enqueue_debounced', queued.append)
    init_db()
    client = TestClient(app)
    user = client.post('/api/users', json={'name': 'Owner', 'email': 'owner@example.com'}).json()
    contact = client.post('/api/contacts', json={'name': 'Alex', 'email': 'alex@example.com'}).json()
    url = f'/api/contacts/{contact["id"]}/transcript-imports'
    assert client.post(url, json={'user_id': user['id'], 'title': ' ', 'text': 'hello'}).status_code == 422
    assert client.post(url, json={'user_id': 'missing', 'title': 'Call', 'text': 'hello'}).status_code == 404
    response = client.post(url, json={'user_id': user['id'], 'title': 'Call', 'text': 'Alex: Launch is in June.\nMore detail.\nSam: Understood.'})
    assert response.status_code == 201
    assert queued == [contact['id']]
    with db_session() as conn:
        rows = conn.execute('SELECT speaker_name, text, speaker_user_id FROM meeting_transcripts ORDER BY ordinal').fetchall()
        assert [(r['speaker_name'], r['text'], r['speaker_user_id']) for r in rows] == [('Alex', 'Launch is in June.\nMore detail.', None), ('Sam', 'Understood.', None)]
    source = client.get(f'/api/sources/transcript/{response.json()["id"]}__chunk_0', params={'viewer_user_id': user['id']}).json()
    assert 'Launch is in June' in source['content']
    assert not source['restricted']


def test_long_unlabelled_transcript_is_split_without_losing_text():
    text = 'x' * 5000
    turns = routes_transcripts.parse_transcript(text)
    assert ''.join(t['text'] for t in turns) == text
    assert all(t['speakerName'] == 'Unknown' and len(t['text']) <= 2000 for t in turns)
