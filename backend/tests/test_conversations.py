from app.services.membership import POLICY
CONSENT = {k: POLICY[k] for k in ("terms_version", "privacy_version")}
import json
import pytest
from fastapi import HTTPException
from app.services import conversations as c, auth, store
from app.pipelines.vertex_search import event

@pytest.fixture(autouse=True)
def summary_model(monkeypatch):
    monkeypatch.setattr(c.gemini,'generate',lambda payload,*args:json.dumps({'text':'摘要：'+json.loads(payload)['turns'][0]['question']}))


def complete(sid,question='保留來源與研究限制',document_id='source'):
    tid,context=c.begin(sid,question)
    frames=iter([event({'type':'sources','sources':[{'document_id':document_id,'version':2}],'response_language':'zh-TW','context_city':'台北'}),
                 event({'type':'chunk','text':'有引用的回答 [1]'}),event({'type':'done','status':'completed'})])
    list(c.stream(sid,tid,frames))
    return tid,context


def test_roundtrip_restore_and_private_ownership(source):
    sid=c.create_session()['id']
    tid,_=complete(sid,document_id=source['id'])
    saved=c.read_session(sid)
    assert saved['messages'][0]['content']=='保留來源與研究限制'
    assert saved['messages'][1]['content']=='有引用的回答 [1]'
    assert saved['messages'][1]['citations'][0]['version']==2
    token=auth.current_user.set(auth.User('admin','admin@example.test'))
    try:
        assert c.list_sessions()==[]
        for action in (lambda:c.read_session(sid),lambda:c.begin(sid,'偷看'),lambda:c.delete_session(sid),lambda:c.rename_session(sid,c.Rename(title='偷改'))):
            with pytest.raises(HTTPException) as e:action()
            assert e.value.status_code==404
    finally:auth.current_user.reset(token)


def test_summary_provenance_and_resume_context():
    sid=c.create_session()['id']
    ids=[complete(sid,f'問題{i}')[0] for i in range(5)]
    saved=c.read_session(sid)
    assert len(saved['summaries'])==2
    assert saved['summaries'][0]['through_sequence']==1
    assert saved['summaries'][1]['source_turn_ids']==ids[:2]
    assert saved['summaries'][1]['method']=='extractive-v2'
    tid,context=c.begin(sid,'續問')
    assert context.persisted and context.summary==saved['summaries'][-1]['text']
    assert len(context.history)==6
    assert context.history[0].id==ids[2]+'-user'
    assert context.city=='台北'
    c.finish(sid,tid,'',[],None,None,'failed')


def test_interruption_and_overlap():
    sid=c.create_session()['id']
    tid,_=c.begin(sid,'提問')
    with pytest.raises(HTTPException) as e:c.begin(sid,'同時提問')
    assert e.value.status_code==409
    with pytest.raises(HTTPException):c.delete_session(sid)
    gen=c.stream(sid,tid,iter([event({'type':'chunk','text':'部分回答'}),event({'type':'done','status':'completed'})]))
    next(gen);gen.close()
    saved=c.read_session(sid)
    assert saved['messages'][1]['content']=='部分回答'
    assert saved['messages'][1]['status']=='interrupted'
    tid,context=c.begin(sid,'重問')
    assert context.history==[]
    c.finish(sid,tid,'',[],None,None,'failed')


def test_summary_failure_fallback_keeps_history(monkeypatch):
    monkeypatch.setattr(c.gemini,'generate',lambda *args: (_ for _ in ()).throw(ValueError('failed')))
    sid=c.create_session()['id']
    ids=[complete(sid,f'需求{i}')[0] for i in range(5)]
    saved=c.read_session(sid)
    assert saved['summaries'][-1]['method']=='extractive-v2'
    assert '需求0' in saved['summaries'][-1]['text'] and '需求1' in saved['summaries'][-1]['text']
    assert saved['summaries'][-1]['source_turn_ids']==ids[:2]
    assert len(saved['messages'])==10
    c.rename_session(sid,c.Rename(title='研究'))
    assert c.list_sessions()[0]['title']=='研究'
    c.delete_session(sid)
    assert c.list_sessions()==[]
    with store.session() as db:
        from sqlalchemy import select
        assert db.scalar(select(store.ChatTurn)) is None
        assert db.scalar(select(store.ChatSummary)) is None


def test_stream_api_uses_server_context(monkeypatch):
    import app.main as main
    from app.api import routes
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main,'session_manager',None)
    monkeypatch.setattr(auth.id_token,'verify_oauth2_token',lambda *args:{'sub':'editor','email':'editor@example.test','email_verified':True})
    seen=[]
    def upstream(**kwargs):
        seen.append(kwargs['research_context'])
        yield event({'type':'sources','sources':[],'response_language':'zh-TW','context_city':None})
        yield event({'type':'chunk','text':'持久回答'})
        yield event({'type':'done','status':'completed'})
    monkeypatch.setattr(routes,'stream_city_governance_rag_vertex',upstream)
    headers={'origin':'http://localhost:5173'}
    with TestClient(main.app) as client:
        client.post('/api/auth/login',json={**CONSENT, 'credential':'synthetic'},headers=headers)
        sid=client.post('/api/sessions',headers=headers).json()['id']
        for i in range(2):
            response=client.post('/api/chat/stream',json={'session_id':sid,'query':f'問題{i}','research_context':{'summary':'偽造摘要'}},headers=headers)
            assert response.status_code==200 and 'completed' in response.text
        assert seen[0].summary=='' and seen[1].history[0].content=='問題0'
        assert len(client.get('/api/sessions/'+sid).json()['messages'])==4


def test_expired_lease_recovery_and_stale_writer():
    sid=c.create_session()['id']
    old,_=c.begin(sid,'意外中斷')
    with store.session() as db:
        db.get(store.ChatSession,sid).busy_until=0
        db.commit()
    new,_=c.begin(sid,'新的追問')
    c.finish(sid,old,'過期回答',[],None,None,'completed')
    with store.session() as db:
        assert db.get(store.ChatTurn,old).status=='interrupted'
        assert db.get(store.ChatSession,sid).busy_until>0
    c.finish(sid,new,'新的回答',[],None,None,'completed')
    store.engine().dispose();store.engine.cache_clear();store.initialize()
    saved=c.read_session(sid)
    assert saved['messages'][-1]['content']=='新的回答'
    assert saved['messages'][1]['status']=='interrupted'


def test_persisted_summary_is_not_silently_rewritten(monkeypatch):
    from app.services import context
    monkeypatch.setattr(context.gemini,'generate',lambda *args,**kwargs:json.dumps({
        'retrieval_query':'獨立查詢','summary':'未追溯的新摘要','city':None}))
    supplied=context.ResearchContext(persisted=True,summary='已追溯的摘要',history=[
        context.HistoryMessage(id=str(i),role='user',content='近期提問') for i in range(6)])
    value=context.prepare('續問',supplied)
    assert value['summary']=='已追溯的摘要'
    assert len(value['history'])==6
    assert value['retrieval_query']=='獨立查詢'


def test_default_conversation_title_can_be_localized_without_translating_user_content():
    sid = c.create_session()['id']
    assert c.list_sessions()[0]['default_title'] is True
    c.rename_session(sid, c.Rename(title='我的研究'))
    assert c.list_sessions()[0]['default_title'] is False
    assert c.list_sessions()[0]['title'] == '我的研究'
    # A first question matching the old default is still user content.
    complete(sid, '新對話')
    assert c.list_sessions()[0]['title'] == '新對話'
    assert c.list_sessions()[0]['default_title'] is False


def test_translate_saved_excerpt_of_existing_source(monkeypatch,source):
    from app.services.gemini_translation import GeminiTranslator
    from unittest.mock import Mock
    monkeypatch.setattr(c.settings, 'TRANSLATION_RUNTIME', 'gemini')
    monkeypatch.setattr(c.settings, 'TRANSLATION_REQUESTS_PER_USER_HOUR', 1)
    translate = Mock(return_value='Chatico 提供市政服務。')
    monkeypatch.setattr(GeminiTranslator, 'translate', translate)
    sid = c.create_session()['id']
    tid, _ = c.begin(sid, 'What does Chatico do?')
    excerpt = 'Chatico provides city services.'
    citation = dict(citation_id=1, document_id=source['id'], snippet=excerpt, language='en')
    frames = c.stream(sid, tid, iter([event({'type':'sources', 'sources':[citation]}),
                                      event({'type':'done'})]))
    assert json.loads(next(frames).removeprefix('data: '))['turn_id'] == tid
    request = c.ExcerptTranslation(language='zh-TW')
    assert c.translate_saved_excerpt(sid, tid, 1, request)['text'] == translate.return_value
    translate.assert_called_once_with(excerpt, 'en', 'zh-TW')
    list(frames)
    restored = c.read_session(sid)['messages'][-1]
    assert c.translate_saved_excerpt(sid, restored['id'], 1, c.ExcerptTranslation(language='en'))['text'] == excerpt
    with pytest.raises(HTTPException) as limited:
        c.translate_saved_excerpt(sid, tid, 1, request)
    assert limited.value.status_code == 429
    token = auth.current_user.set(auth.User('admin', 'admin@example.test'))
    try:
        own = c.create_session()['id']
        for session in (own, sid):
            with pytest.raises(HTTPException) as denied:
                c.translate_saved_excerpt(session, tid, 1, request)
            assert denied.value.status_code == 404
    finally:
        auth.current_user.reset(token)


def test_missing_references_removed_from_history_and_followup(source):
    sid = c.create_session()['id']
    tid, _ = c.begin(sid, 'Chatico?')
    kept = {'citation_id':2, 'document_id':source['id']}
    external = {'citation_id':3, 'link':'https://example.test/source'}
    lost = {'citation_id':1, 'document_id':'deleted-copy', 'snippet':'Saved excerpt'}
    answer = 'A[1]. B[citation_1, citation:2][3]. Year [2026].'
    c.finish(sid, tid, answer, [lost, kept, external], 'en', None, 'completed')
    restored = c.read_session(sid)['messages'][-1]
    assert restored['content'] == 'A. B[2][3]. Year [2026].'
    assert restored['citations'] == [kept, external]
    _, context = c.begin(sid, 'Follow up')
    assert context.history[-1].content == restored['content']
    assert 'deleted-copy' not in context.history[-1].source_ids
    with pytest.raises(HTTPException) as missing:
        c.translate_saved_excerpt(sid, tid, 1, c.ExcerptTranslation(language='en'))
    assert missing.value.status_code == 404
