import time
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.services import auth, store, membership as m, audit
from app.core.config import settings

CONSENT = {key:m.POLICY[key] for key in ('terms_version','privacy_version')}
HEADERS = {'origin':'http://localhost:5173'}

@pytest.fixture
def client(monkeypatch):
    import app.main as main
    monkeypatch.setattr(main,'session_manager',None)
    monkeypatch.setattr(auth.id_token,'verify_oauth2_token',lambda credential,*args:{
        'sub':credential,'email':credential+'@example.test','email_verified':True,'name':'Display '+credential})
    with TestClient(main.app) as c:
        yield c

def login(c, who='admin', **changes):
    return c.post('/api/auth/login',headers=HEADERS,json={'credential':who,**CONSENT,'application_reason':'Research' if who=='new' else '',**changes})

def test_registration_requires_consent_and_admin_approval(client):
    assert login(client,'new',terms_version='old').status_code==428
    with store.session() as db:
        assert db.get(store.WorkspaceAccount,'new@example.test') is None
    result=login(client,'new')
    assert result.status_code==202 and result.json()['request']['status']=='pending'
    request_id=result.json()['request']['id']
    assert not client.cookies.get('governance_session')
    for path in ['/api/account','/api/library','/api/accounts']:
        assert client.get(path).status_code==401
    assert client.post('/api/auth/mcp-token',headers=HEADERS).status_code==401
    assert client.get('/api/library',headers={'Authorization':'Bearer new'}).status_code==403
    assert login(client,'new').json()['request']['id']==request_id
    assert login(client).status_code==200
    # Direct enable cannot accidentally bypass the pending review.
    assert client.patch('/api/accounts/new@example.test',headers=HEADERS,json={'role':'admin','active':True}).status_code==409
    approved=client.post(f'/api/accounts/requests/{request_id}/review',headers=HEADERS,json={'decision':'approve','note':'Approved as reader'})
    assert approved.status_code==200
    assert login(client,'new').json()=={'email':'new@example.test','editor':False,'admin':False}
    me=client.get('/api/account').json()
    assert me['display_name']=='Display new' and me['subject']=='new'
    assert len(me['consents'])==1 and me['consents'][0]['policy_hash']==m.POLICY_HASH
    assert client.get('/api/accounts/requests').status_code==403
    assert login(client,'new').status_code==200
    assert len(client.get('/api/account').json()['consents'])==1


def test_identity_first_consent_persists_across_logins_and_policy_updates(client, monkeypatch):
    identity = {'credential':'new'}
    def identify():
        return client.post('/api/auth/login', headers=HEADERS, json=identity)

    first = identify()
    assert first.status_code == 202
    assert first.json()['access_status'] == 'application_required'
    assert first.json()['email'] == 'new@example.test'
    assert first.json()['policy']['terms_version'] == CONSENT['terms_version']
    assert client.get('/api/library').status_code == 401
    with store.session() as db:
        assert db.get(store.AccountProfile, 'new@example.test') is None
        assert db.get(store.WorkspaceAccount, 'new@example.test') is None
    assert login(client, 'new', privacy_version='').status_code == 428
    registration = login(client, 'new').json()
    assert registration['access_status'] == 'pending'
    login(client)
    review = client.post(f"/api/accounts/requests/{registration['request']['id']}/review",
                         headers=HEADERS, json={'decision':'approve','note':'Approved'})
    assert review.status_code == 200
    assert identify().status_code == 200
    client.post('/api/auth/logout', headers=HEADERS)
    assert identify().status_code == 200
    assert len(client.get('/api/account').json()['consents']) == 1

    monkeypatch.setitem(m.POLICY, 'privacy_version', 'next')
    assert client.get('/api/account').status_code == 428
    assert identify().json()['access_status'] == 'consent_required'
    assert not client.cookies.get('governance_session')
    assert login(client, 'new').status_code == 428
    assert login(client, 'new', privacy_version='next').status_code == 200
    assert identify().status_code == 200
    records = client.get('/api/account').json()['consents']
    assert len(records) == 2 and records[0]['privacy_version'] == 'next'


def test_registration_rejection_does_not_auto_register_again(client):
    req=login(client,'new').json()['request']['id']
    login(client)
    assert client.post(f'/api/accounts/requests/{req}/review',headers=HEADERS,json={'decision':'reject','note':'No access granted'}).status_code==200
    res=login(client,'new')
    assert res.status_code==202 and res.json()['request']['status']=='rejected'
    assert res.json()['request']['review_note']=='No access granted'
    assert client.get('/api/library').status_code==401


def test_unlisted_user_must_submit_form_before_appearing_in_account_list(client):
    for reason in ['', '   ']:
        result = login(client, 'new', application_reason=reason)
        assert result.json()['access_status'] == 'application_required'
    login(client)
    assert all(row['email'] != 'new@example.test' for row in client.get('/api/accounts').json())
    application = login(client, 'new').json()['request']
    assert login(client, 'new').json()['request']['id'] == application['id']
    login(client)
    row = next(row for row in client.get('/api/accounts').json() if row['email']=='new@example.test')
    assert not row['active']
    assert row['pending_request'] == {'id':application['id'], 'kind':'register', 'reason':'Research'}


def test_retired_deactivation_request_is_hidden_and_does_not_block_deletion(client):
    login(client, 'reader')
    assert client.post('/api/account/requests', headers=HEADERS, json={'kind':'deactivate'}).status_code == 422
    with store.session() as db:
        db.add(store.AccountRequest(id='legacy', email='reader@example.test', subject='reader', kind='deactivate'))
        db.commit()
    assert client.get('/api/account').json()['requests'] == []
    assert client.post('/api/account/requests', headers=HEADERS, json={'kind':'delete_personal_data'}).status_code == 201
    login(client)
    assert all(r['id'] != 'legacy' for r in client.get('/api/accounts/requests').json())
    assert client.post('/api/accounts/requests/legacy/review', headers=HEADERS,
                       json={'decision':'approve', 'note':'Old request'}).status_code == 404


def test_identity_binding_and_consent_cannot_be_bypassed(client,monkeypatch):
    login(client,'editor')
    monkeypatch.setattr(auth.id_token,'verify_oauth2_token',lambda *args:{'sub':'different-person','email':'editor@example.test','email_verified':True})
    assert login(client,'editor').status_code==403
    with store.session() as db:
        db.get(store.AccountProfile,'editor@example.test').privacy_version='obsolete';db.commit()
    assert client.get('/api/library').status_code==428
    assert client.get('/api/library',headers={'Authorization':'Bearer editor'}).status_code==428


def test_request_ownership_cancellation_and_admin_boundary(client):
    login(client,'reader')
    row=client.post('/api/account/requests',headers=HEADERS,json={'kind':'delete_personal_data'}).json()
    assert client.post('/api/account/requests',headers=HEADERS,json={'kind':'delete_personal_data'}).status_code==409
    assert client.post(f"/api/accounts/requests/{row['id']}/review",headers=HEADERS,json={'decision':'approve','note':'x'}).status_code==403
    login(client,'editor')
    assert client.delete('/api/account/requests/'+row['id'],headers=HEADERS).status_code==404
    login(client,'reader')
    assert client.delete('/api/account/requests/'+row['id'],headers=HEADERS).status_code==200
    assert client.get('/api/account').json()['requests'][0]['status']=='cancelled'


def test_deactivation_revokes_old_cookie_and_token_after_reenable(client):
    login(client,'editor')
    cookie=client.cookies.get('governance_session')
    token=client.post('/api/auth/mcp-token',headers=HEADERS).json()['token']
    login(client)
    assert client.patch('/api/accounts/editor@example.test',headers=HEADERS,json={'role':'editor','active':False}).status_code==200
    assert client.patch('/api/accounts/editor@example.test',headers=HEADERS,json={'role':'editor','active':True}).status_code==200
    client.cookies.clear();client.cookies.set('governance_session',cookie)
    assert client.get('/api/auth/me').status_code==401
    assert client.get('/mcp',headers={'Authorization':'Bearer '+token}).status_code==401
    assert login(client,'editor').status_code==200


def test_last_admin_cannot_approve_own_deletion(client):
    login(client)
    row=client.post('/api/account/requests',headers=HEADERS,json={'kind':'delete_personal_data'}).json()
    assert client.post(f"/api/accounts/requests/{row['id']}/review",headers=HEADERS,json={'decision':'approve','note':'disable'}).status_code==409
    assert client.get('/api/auth/me').json()['admin']


def test_personal_deletion_waits_for_generation_and_preserves_research(client,source):
    login(client,'editor')
    sid=client.post('/api/sessions',headers=HEADERS).json()['id']
    with store.session() as db:
        db.get(store.ChatSession,sid).busy_until=time.time()+600
        db.add(store.ChatTurn(id='turn',session_id=sid,sequence=1,question='private',answer='private'))
        db.add(store.Job(id='output',owner='editor',email='editor@example.test',kind='pdf',status='completed',payload={},expires_at=time.time()+3600))
        db.add(store.Job(id='research-index',owner='editor',email='editor@example.test',kind='index',status='queued',payload={},expires_at=time.time()+3600))
        db.commit()
    store.put_bytes('jobs/output/report.pdf',b'private','application/pdf')
    row=client.post('/api/account/requests',headers=HEADERS,json={'kind':'delete_personal_data'}).json()
    login(client)
    res=client.post(f"/api/accounts/requests/{row['id']}/review",headers=HEADERS,json={'decision':'approve','note':'Research documents, audit and backups retained separately.'})
    assert res.json()['status']=='processing'
    assert client.patch('/api/accounts/editor@example.test',headers=HEADERS,json={'role':'editor','active':True}).status_code==409
    with store.session() as db:
        db.get(store.ChatSession,sid).busy_until=0;db.commit()
    m.resume_deletions();m.resume_deletions()
    with store.session() as db:
        assert db.get(store.ChatSession,sid) is None and db.get(store.ChatTurn,'turn') is None
        assert db.get(store.Job,'output') is None
        assert db.get(store.Job,'research-index') is not None
        assert db.get(store.Document,source['id']) is not None
        request=db.get(store.AccountRequest,row['id'])
        assert request.status=='completed' and request.result['tasks_deleted']==1
        assert db.get(store.WorkspaceAccount,'editor@example.test').active is False
    assert not store.local_path('jobs/output/report.pdf').exists()
    assert login(client,'editor').json()['access_status']=='application_required'


def test_security_headers_on_unauthenticated_and_policy_responses(client,monkeypatch):
    monkeypatch.setattr(settings,'ENVIRONMENT','production')
    for path in ['/api/library','/api/auth/policies','/api/health']:
        r=client.get(path)
        assert r.headers['x-content-type-options']=='nosniff'
        assert r.headers['x-frame-options']=='DENY'
        assert 'max-age=' in r.headers['strict-transport-security']
        assert "frame-ancestors 'none'" in r.headers['content-security-policy']
        assert 'no-store' in r.headers['cache-control']
    assert client.get('/api/auth/policies').json()['policy_hash']==m.POLICY_HASH


def test_failed_login_alert_once_per_shared_window(monkeypatch,caplog):
    import logging
    monkeypatch.setattr(settings,'AUTH_FAILURE_ALERT_THRESHOLD',3)
    caplog.set_level(logging.WARNING,logger='city-governance-audit')
    for _ in range(5):audit.record('auth.login.failed',actor='anonymous',status='failed')
    with store.session() as db:
        alerts=list(db.scalars(select(store.AuditLog).where(store.AuditLog.action=='auth.failure_spike')))
    assert len(alerts)==1 and alerts[0].details['count']==3
    assert any('"severity": "WARNING"' in r.message and 'auth.failure_spike' in r.message for r in caplog.records)


def test_pdf_preview_allows_only_same_origin_framing():
    from fastapi import FastAPI, Response
    from app.services.security_headers import SecurityHeadersMiddleware
    app=FastAPI()
    @app.get('/api/artifacts/output/download/result.pdf')
    def pdf():return Response(b'%PDF-test',media_type='application/pdf')
    app.add_middleware(SecurityHeadersMiddleware)
    with TestClient(app) as c:
        r=c.get('/api/artifacts/output/download/result.pdf')
        assert r.headers['x-frame-options']=='SAMEORIGIN'
        assert "frame-ancestors 'self'" in r.headers['content-security-policy']
        assert c.get('/missing').headers['x-frame-options']=='DENY'


def test_deleting_pending_registration_prevents_later_approval(client):
    request_id = login(client, 'new').json()['request']['id']
    login(client)
    assert client.delete('/api/accounts/new%40example.test', headers=HEADERS).is_success
    review = client.post(f'/api/accounts/requests/{request_id}/review', headers=HEADERS,
                         json={'decision':'approve', 'note':'Reviewed'})
    assert review.status_code == 409
    assert login(client, 'new', application_reason='').json()['access_status'] == 'application_required'
    new_request = login(client, 'new').json()['request']
    assert new_request['status'] == 'pending' and new_request['id'] != request_id
    login(client)
    row = next(r for r in client.get('/api/accounts').json() if r['email']=='new@example.test')
    assert not row['active'] and row['pending_request']['id'] == new_request['id']


def test_disabled_account_reapplies_and_admin_can_read_prior_logins(client):
    login(client, 'editor')
    history = '/api/accounts/editor@example.test/login-history'
    assert client.get(history).status_code == 403
    login(client)
    times = client.get(history).json()
    assert times and times == sorted(times, reverse=True)
    assert client.patch('/api/accounts/editor@example.test', headers=HEADERS,
                        json={'role':'editor','active':False}).is_success
    prompt = client.post('/api/auth/login', headers=HEADERS, json={'credential':'editor'}).json()
    assert prompt['access_status']=='application_required' and not prompt['consent_required']
    body = {'credential':'editor','application_reason':'Research'}
    pending = client.post('/api/auth/login', headers=HEADERS, json=body).json()
    assert pending['access_status']=='pending'
    assert client.post('/api/auth/login', headers=HEADERS, json=body).json()==pending
    assert client.get('/api/library').status_code==401
    login(client)
    assert client.get(history).json()==times
    review = client.post(f"/api/accounts/requests/{pending['request']['id']}/review", headers=HEADERS,
                         json={'decision':'approve','note':'Approved'})
    assert review.is_success
    assert login(client,'editor').json()['editor'] is False


def test_three_month_login_history_includes_more_than_fifty_rows(client):
    from datetime import datetime
    now = datetime.fromisoformat('2024-05-31T08:30:00+08:00').timestamp()
    assert audit.login_history_start(now) == datetime.fromisoformat('2024-02-29T08:30:00+08:00').timestamp()
    login(client)
    cutoff = audit.login_history_start(time.time())
    recent = [cutoff + 3600 + i for i in range(63)]
    with store.session() as db:
        for i, timestamp in enumerate([cutoff - 3600, *recent]):
            db.add(store.AuditLog(id=f'history-{i}', actor='reader@example.test', action='auth.login.succeeded',
                                  created_at=timestamp, entry_hash='test'))
        db.commit()
    assert client.get('/api/accounts/reader@example.test/login-history').json() == recent[::-1]
