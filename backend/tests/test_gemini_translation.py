import json
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from app.core.config import settings
from app.services import gemini, store, translations as tr
from app.services.gemini_translation import GeminiTranslator
from test_translations import publish


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', True)
    monkeypatch.setattr(settings, 'TRANSLATION_RUNTIME', 'gemini')
    monkeypatch.setattr(settings, 'TRANSLATION_MODEL', 'gemini-test')
    monkeypatch.setattr(settings, 'TRANSLATION_MODEL_REVISION', 'test-v1')
    monkeypatch.setattr(settings, 'TRANSLATION_RULES_VERSION', 'gemini-v1')
    def translate(contents, *args, **kwargs):
        return json.dumps({'segments':[{'id':s['id'], 'text':s['text'].replace('City', '都市')}
                                      for s in json.loads(contents)['segments']]})
    model = Mock(side_effect=translate)
    monkeypatch.setattr(gemini, 'generate', model)
    return model


def test_requested_chunk_completes_and_shared_cache_avoids_further_calls(source, online):
    pub = publish(source)
    tr.backfill()
    chunk_id = pub.chunks[0]['id']
    assert tr.read(source['id'], 'ja', chunk_ids=[chunk_id])['chunks'][0]['status'] == 'queued'
    assert online.call_count == 0
    result = tr.read(source['id'], 'ja', chunk_ids=[chunk_id], enqueue=True)
    assert result['complete']
    assert tr.read(source['id'], 'ja', chunk_ids=[chunk_id], enqueue=True) == result
    assert online.call_count == 1
    assert tr.statistics(language='fr') == {'queued':len(pub.chunks)}
    assert online.call_args.kwargs['model'] == 'gemini-test'
    with store.session() as db:
        assert db.scalar(select(store.RateLimit)).count == 1


def test_one_post_handles_one_chunk_then_next_post_continues(source, online):
    pub = publish(source)
    with store.session() as db:
        p = db.get(store.Publication, pub.id)
        p.chunks = [pub.chunks[0], {**pub.chunks[0], 'id':'second', 'content':'City policy.'}]
        db.commit()
    result = tr.read(source['id'], 'ja', enqueue=True)
    assert sorted(c['status'] for c in result['chunks']) == ['completed', 'queued']
    assert online.call_count == 1
    assert tr.read(source['id'], 'ja', enqueue=True)['complete']
    assert online.call_count == 2


def test_second_reader_observes_lease_and_does_not_call_model(source, online):
    publish(source)
    translate = online.side_effect
    def during_call(*args, **kwargs):
        observed = tr.read(source['id'], 'ja', enqueue=True)
        assert observed['chunks'][0]['status'] == 'running'
        return translate(*args, **kwargs)
    online.side_effect = during_call
    assert tr.read(source['id'], 'ja', enqueue=True)['complete']
    assert online.call_count == 1


def test_dead_request_is_recoverable_from_reader_poll_without_an_external_worker(source, online):
    publish(source)
    tr.backfill()
    stale, _ = tr.claim(source['id'], 'ja')
    with store.session() as db:
        db.get(store.ChunkTranslation, stale.id).lease_until = 0
        db.commit()
    result = tr.read(source['id'], 'ja')
    assert result['chunks'][0]['status'] == 'queued'
    assert result['chunks'][0]['error'] == 'worker_interrupted'
    with store.session() as db:
        assert db.get(store.ChunkTranslation, stale.id).status == 'running'  # GET makes no writes
    assert tr.read(source['id'], 'ja', enqueue=True)['complete']
    assert not tr.finish(stale, text='stale result')
    assert online.call_count == 1


def test_rate_limit_preserves_queue_and_cached_results(source, online, monkeypatch):
    monkeypatch.setattr(settings, 'TRANSLATION_REQUESTS_PER_USER_HOUR', 1)
    publish(source)
    assert tr.read(source['id'], 'ja', enqueue=True)['complete']
    with pytest.raises(HTTPException) as error:
        tr.read(source['id'], 'fr', enqueue=True)
    assert error.value.status_code == 429
    assert tr.statistics(language='fr') == {'queued':1}
    assert tr.read(source['id'], 'ja', enqueue=True)['complete']
    assert online.call_count == 1


def test_another_authorized_reader_reuses_the_saved_translation(source, online):
    from app.services.auth import User, current_user
    publish(source)
    result = tr.read(source['id'], 'ja', enqueue=True)
    with store.session() as db:
        db.get(store.Document, source['id']).shared = True
        db.commit()
    token = current_user.set(User('other', 'other@example.test'))
    try:
        assert tr.read(source['id'], 'ja', enqueue=True) == result
        assert online.call_count == 1
    finally:
        current_user.reset(token)


def test_republication_during_inference_rejects_stale_response(source, online):
    publish(source)
    translate = online.side_effect
    def republish(*args, **kwargs):
        publish(source, 2, contents='New policy.')
        return translate(*args, **kwargs)
    online.side_effect = republish
    with pytest.raises(HTTPException) as error:
        tr.read(source['id'], 'ja', enqueue=True)
    assert error.value.status_code == 409


def test_api_retry_is_explicit_scoped_and_charged_to_same_quota(source, online, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.workspace import router
    monkeypatch.setattr(settings, 'TRANSLATION_MAX_ATTEMPTS', 1)
    pub = publish(source)
    success = online.side_effect
    online.side_effect = TimeoutError()
    tr.read(source['id'], 'fr', enqueue=True)
    app = FastAPI(); app.include_router(router)
    client = TestClient(app)
    url = f'/api/library/{source["id"]}/translations'
    body = {'language':'ja', 'version':1, 'chunk_ids':[pub.chunks[0]['id']]}
    assert client.post(url, json=body).json()['chunks'][0]['status'] == 'failed'
    online.side_effect = success
    assert client.post(url, json=body).json()['chunks'][0]['status'] == 'failed'
    result = client.post(url, json={**body, 'retry_failed':True})
    assert result.status_code == 200 and result.json()['complete']
    assert tr.statistics(language='fr') == {'failed':1}
    assert online.call_count == 3
    with store.session() as db:
        assert db.scalar(select(store.RateLimit)).count == 3


def test_access_is_rechecked_after_model_call(source, online):
    from app.services.auth import User, current_user
    publish(source)
    with store.session() as db:
        db.get(store.Document, source['id']).shared = True
        db.commit()
    translate = online.side_effect
    def revoke(*args, **kwargs):
        with store.session() as db:
            db.get(store.Document, source['id']).shared = False
            db.commit()
        return translate(*args, **kwargs)
    online.side_effect = revoke
    token = current_user.set(User('other', 'other@example.test'))
    try:
        with pytest.raises(HTTPException) as error:
            tr.read(source['id'], 'ja', enqueue=True)
        assert error.value.status_code == 404
        with pytest.raises(HTTPException):
            tr.read(source['id'], 'ja', enqueue=True)
        assert online.call_count == 1
    finally:
        current_user.reset(token)


def test_errors_are_persisted_bounded_and_polling_does_not_reset_attempts(source, online, monkeypatch):
    monkeypatch.setattr(settings, 'TRANSLATION_MAX_ATTEMPTS', 2)
    publish(source)
    online.side_effect = TimeoutError('private upstream details')
    first = tr.read(source['id'], 'ja', enqueue=True)['chunks'][0]
    assert first['status'] == 'queued' and first['error'] == 'model_unavailable'
    tr.read(source['id'], 'ja', enqueue=True)
    assert online.call_count == 1  # persisted backoff
    with store.session() as db:
        db.scalar(select(store.ChunkTranslation)).retry_at = 0
        db.commit()
    last = tr.read(source['id'], 'ja', enqueue=True)['chunks'][0]
    assert last['status'] == 'failed' and last['text'] is None and last['attempts'] == 2
    tr.read(source['id'], 'ja', enqueue=True)
    assert online.call_count == 2


def test_gemini_adapter_preserves_layout_urls_and_numbers(online):
    source = '  City\t20\nCity https://example.test/a?q=1\t30\n.... 4'
    assert GeminiTranslator().translate(source, 'en', 'ja') == source.replace('City', '都市')
    payload = online.call_args.args[0]
    assert 'https://' not in payload and '\\t' not in payload


@pytest.mark.parametrize('segments,reason', [
    ([], 'invalid_output'),
    ([{'id':0,'text':'City 20'}, {'id':0,'text':'City 20'}], 'invalid_output'),
    ([{'id':99,'text':'City 20'}], 'invalid_output'),
    ([{'id':0,'text':''}], 'empty_output'),
    ([{'id':0,'text':'City 21'}], 'numbers_mismatch'),
    ([{'id':0,'text':'City\n20'}], 'table_structure_mismatch'),
])
def test_invalid_candidates_are_rejected(online, segments, reason):
    online.side_effect = None
    online.return_value = json.dumps({'segments':segments})
    with pytest.raises(tr.TranslationError, match=reason):
        GeminiTranslator().translate('City 20', 'en', 'ja')


def test_truncation_is_not_saved_as_success(online):
    online.side_effect = gemini.OutputTruncated()
    with pytest.raises(tr.TranslationError, match='output_truncated'):
        GeminiTranslator().translate('City', 'en', 'ja')


@pytest.mark.parametrize('text', ['City 21', 'City\n20', 'City https://example.test/extra 20'])
def test_verification_off_accepts_numeric_layout_and_link_differences(online, monkeypatch, text):
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', False)
    online.side_effect = None
    online.return_value = json.dumps({'segments':[{'id':0, 'text':text}]})
    assert GeminiTranslator().translate('City 20', 'en', 'ja') == text


@pytest.mark.parametrize('segments,reason', [
    ([], 'invalid_output'),
    ([{'id':0,'text':''}], 'empty_output'),
    ([{'id':99,'text':'City 20'}], 'invalid_output'),
])
def test_verification_off_still_requires_complete_usable_response(online, monkeypatch, segments, reason):
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', False)
    online.side_effect = None
    online.return_value = json.dumps({'segments':segments})
    with pytest.raises(tr.TranslationError, match=reason):
        GeminiTranslator().translate('City 20', 'en', 'ja')


def test_sdk_receives_translation_model_deadline_and_no_hidden_retries(monkeypatch):
    from contextlib import contextmanager
    client = Mock()
    client.models.generate_content.return_value = Mock(text='translation', candidates=[], usage_metadata=None)
    @contextmanager
    def fake_client():
        yield client
    monkeypatch.setattr(gemini, 'client', fake_client)
    assert gemini.generate('source', 'translate', model='translation-model', timeout_ms=60000) == 'translation'
    options = client.models.generate_content.call_args.kwargs
    assert options['model'] == 'translation-model'
    assert options['config'].http_options.timeout == 60000
    assert options['config'].http_options.retry_options.attempts == 1
