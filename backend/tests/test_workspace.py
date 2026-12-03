from app.services.membership import POLICY
CONSENT = {k: POLICY[k] for k in ("terms_version", "privacy_version")}
import io
import json
import time
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfReader
from pptx import Presentation
from app.models.artifacts import ArtifactRequest, ArtifactDraft
from app.services import documents, jobs, store, gemini, chunks, renderers
from app.services.auth import User, current_user
from app.core.config import settings


def draft_for(source):
    return {'title':'AI 治理研究','summary':'原始研究摘要。','sections':[{'heading':'核心分析','body':'2026 年有 20 件需審查。','citations':[{'document_id':source['id'],'block_id':'p2'}]}], 'limitations':'合成資料，不能代表真實政策。'}


def artifact_request(source,kind='pdf'):
    return ArtifactRequest(kind=kind,scope='answer',message_ids=['a1'],source_ids=[source['id']],language='zh-TW')


def test_document_preserves_original_and_cleaned_draft():
    result=documents.create(b'Original source content.','source.txt','text/plain',{'language':'en'},'Human corrected text.')
    doc=documents.get(result['id'])
    assert store.get_bytes(doc.original_key)==b'Original source content.'
    assert doc.blocks[0]['text']=='Original source content.'
    assert doc.draft[0]['content']=='Human corrected text.'
    assert doc.published_version==0 and doc.index_status=='unpublished'


def test_private_document_and_job_isolation(source):
    job=jobs.create(artifact_request(source))
    token=current_user.set(User('other','other@example.test'))
    try:
        with pytest.raises(HTTPException) as denied:documents.get(source['id'])
        assert denied.value.status_code==404
        with pytest.raises(HTTPException):jobs.get(job['id'])
        with pytest.raises(HTTPException):jobs.create(artifact_request(source))
    finally:current_user.reset(token)


def test_pdf_draft_confirmation_and_download_bytes(source,monkeypatch):
    monkeypatch.setattr(gemini,'generate',Mock(return_value=json.dumps(draft_for(source))))
    task=jobs.create(artifact_request(source))
    jobs.run(task['id'])
    job=jobs.get(task['id'])
    assert job.status=='awaiting_review' and job.result is None
    jobs.mutate(job.id,'confirm',job.revision,job.draft)
    jobs.run(job.id)
    result=jobs.get(job.id)
    assert result.status=='completed',result.error
    data=store.get_bytes(result.result['files'][0]['key'])
    assert len(PdfReader(io.BytesIO(data)).pages)>=1
    assert result.draft['sections'][0]['citations'][0]['document_id']==source['id']


def test_cancel_retry_expiry_and_delete(source):
    task=jobs.create(artifact_request(source))
    cancelled=jobs.mutate(task['id'],'cancel',task['revision'])
    jobs.run(task['id'])
    assert jobs.get(task['id']).status=='cancelled'
    with pytest.raises(HTTPException):jobs.mutate(task['id'],'retry',task['revision'])
    retried=jobs.mutate(task['id'],'retry',cancelled['revision'])
    assert retried['status']=='queued'
    with store.session() as db:
        db.get(store.Job,task['id']).expires_at=time.time()-1
        db.commit()
    with pytest.raises(HTTPException):jobs.get(task['id'])
    jobs.purge_expired()
    with store.session() as db:assert db.get(store.Job,task['id']) is None


def test_rate_limit(source,monkeypatch):
    monkeypatch.setattr(settings,'JOBS_PER_USER_HOUR',1)
    jobs.create(artifact_request(source))
    with pytest.raises(HTTPException) as exc:jobs.create(artifact_request(source))
    assert exc.value.status_code==429


def test_translation_completeness_and_number_preservation(source,monkeypatch):
    def translate(content,*args,**kwargs):
        block=json.loads(content)['blocks'][0]
        return json.dumps({'blocks':[{'id':block['id'],'text':block['text'],'cells':block['cells']}]})
    monkeypatch.setattr(gemini,'generate',translate)
    request=ArtifactRequest(kind='translation',scope='document',source_ids=[source['id']],language='ja')
    task=jobs.create(request);jobs.run(task['id']);job=jobs.get(task['id'])
    assert job.status=='completed',job.error
    assert len(job.draft['blocks'])==3 and job.draft['complete']
    assert jobs.create(request)['id']==job.id
    assert documents.get(source['id']).blocks[1]['text'].startswith('In 2026')


def test_partial_translation_never_completed(source,monkeypatch):
    def translate(content,*args,**kwargs):
        block=json.loads(content)['blocks'][0]
        return json.dumps({'blocks':[{'id':block['id'],'text':block['text'].replace('20 cases','25 cases')}]})
    monkeypatch.setattr(gemini,'generate',translate)
    task=jobs.create(ArtifactRequest(kind='translation',scope='document',source_ids=[source['id']],language='ja'))
    jobs.run(task['id']);job=jobs.get(task['id'])
    assert job.status=='failed' and job.result is None
    assert len(job.draft['blocks'])==1 and not job.draft['complete']


def test_source_version_change_rejects_cached_generation(source):
    task=jobs.create(artifact_request(source))
    doc=documents.get(source['id'])
    store.put_bytes(doc.original_key,b'Changed original version.',doc.mime)
    with pytest.raises(HTTPException) as exc:jobs.inputs(artifact_request(source),User('editor','editor@example.test'))
    assert exc.value.status_code==409


def test_chunk_save_conflict_merge_and_no_publish(source):
    doc=documents.get(source['id'])
    merged=[dict(id='merged',order=0,content='\n'.join(c['content'] for c in doc.draft),refs=[r for c in doc.draft for r in c['refs']])]
    saved=chunks.save(doc.id,doc.draft_revision,merged)
    assert len(saved['draft'])==1 and saved['published_version']==0
    with pytest.raises(HTTPException):chunks.save(doc.id,doc.draft_revision,merged)
    with pytest.raises(HTTPException) as exc:chunks.publish(doc.id,saved['draft_revision'])
    assert exc.value.status_code==503
    reset=chunks.save(doc.id,saved['draft_revision'],[],True)
    assert len(reset['draft'])==1
    assert {r['block_id'] for r in reset['draft'][0]['refs']}=={'p1','p2','p3'}
    assert all(b['text'] in reset['draft'][0]['content'] for b in doc.blocks)


def test_chunk_invalid_ranges_rejected(source):
    doc=documents.get(source['id']);bad=doc.draft
    bad[0]['refs'][0]['end']=99999
    with pytest.raises(ValueError):chunks.validate(bad,doc.blocks)


def test_statistical_chart_must_trace_actual_number(source):
    doc,blocks=documents.evidence(source['id'])
    value=draft_for(source)
    value['chart']={'type':'bar','title':'Cases','points':[{'label':'Cases','value':20,'unit':'cases','period':'2026','source':{'document_id':doc.id,'block_id':'p2'},'quote':blocks[1]['text']}]}
    jobs.validate_draft(ArtifactDraft.model_validate(value),blocks)
    value['chart']['points'][0]['value']=42
    with pytest.raises(ValueError):jobs.validate_draft(ArtifactDraft.model_validate(value),blocks)


def test_editable_pptx_and_multilingual_pdf(source):
    draft=draft_for(source)
    sources=[dict(id=source['id'],title=source['title'],version=source['original_hash'],language='en')]
    for language in ['zh-TW','en','ja']:
        draft['title']='City governance' if language=='en' else '城市治理 / 都市ガバナンス'
        data=renderers.pdf(draft,language,sources)
        assert PdfReader(io.BytesIO(data)).pages
        slides=Presentation(io.BytesIO(renderers.pptx(draft,language,sources)))
        assert any(shape.has_text_frame and draft['title'] in shape.text for slide in slides.slides for shape in slide.shapes)


def test_auth_rejects_anonymous_and_untrusted_origin(monkeypatch):
    from app.main import app
    with TestClient(app) as client:
        assert client.get('/api/auth/config').status_code==200
        assert client.get('/api/library').status_code==401
        assert client.post('/api/artifacts',json={}).status_code==401
        assert client.post('/api/auth/login',json={**CONSENT, 'credential':'x'}).status_code==403
        assert client.get('/api/health').status_code==200


def test_api_cookie_session_and_mcp_tool_contract(source,monkeypatch):
    from app.services import auth
    from app.main import app
    from app.mcp.server import mcp
    import app.main as main_module
    monkeypatch.setattr(main_module,'session_manager',None)
    import asyncio
    monkeypatch.setattr(auth,'verify_google_identity',lambda token:{'sub':'editor','email':'editor@example.test','email_verified':True})
    with TestClient(app) as client:
        response=client.post('/api/auth/login',json={**CONSENT, 'credential':'test'},headers={'origin':'http://localhost:5173'})
        assert response.status_code==200
        assert client.get('/api/library').status_code==200
        assert client.get('/api/library/'+source['id']).json()['id']==source['id']
    tools=asyncio.run(mcp.list_tools())
    ask=next(t for t in tools if t.name=='ask_city_ai_governance_rag')
    assert 'response_language' in ask.inputSchema['properties'] and 'language' not in ask.inputSchema['properties']


def test_pdf_keeps_cjk_and_escapes_untrusted_markup():
    rendered=renderers.pdf_text('城市 <img src="https://example.test">\nReview & approval')
    assert '<img' not in rendered and '&lt;img' in rendered
    assert '<font name="CJK">城市 ' in rendered or '<font name="CJK">城市</font>' in rendered
    assert '<br/>' in rendered and 'Review &amp; approval' in rendered
    assert renderers.pdf_text('中文，句號。')=='<font name="CJK">中文，句號。</font>'
    assert renderers.pdf_text('한국어')=='<font name="CJK">한국어</font>'


def test_removed_document_language_rejected_before_storage(monkeypatch):
    writes=[]
    monkeypatch.setattr(store,'put_bytes',lambda *args:writes.append(args))
    with pytest.raises(HTTPException) as error:
        documents.create(b'Synthetic policy text.','unsupported.txt','text/plain',{'language':'ar'})
    assert error.value.status_code==422 and writes==[]


def test_docx_extraction_keeps_heading_table_and_paragraph_order():
    from docx import Document
    word=Document()
    word.add_heading('Policy 2026',level=1)
    table=word.add_table(rows=2,cols=2)
    for row,values in zip(table.rows,[['Period','Cases'],['2026','20']]):
        for cell,value in zip(row.cells,values):cell.text=value
    word.add_paragraph('Automatic approval is prohibited.')
    data=io.BytesIO();word.save(data)
    blocks,warnings=documents.extract(data.getvalue(),'policy.docx')
    assert [b['kind'] for b in blocks]==['heading','table','table','paragraph']
    assert blocks[1]['cells']==[['Period','Cases']]
    assert blocks[2]['cells']==[['2026','20']]
    assert blocks[3]['text']=='Automatic approval is prohibited.' and not warnings
    draft=documents.baseline(blocks,limit=100)
    chunks.validate(draft,blocks)
    assert any('Period：2026' in c['content'] and 'Cases：20' in c['content'] for c in draft)
    assert all(not ('Automatic approval' in c['content'] and 'Cases：20' in c['content']) for c in draft)


def test_long_table_row_splits_on_fields_and_keeps_header_and_row_refs():
    blocks=[dict(id='p1',text='Name\tAssessment',page=2,kind='table',cells=[['Name','Assessment']],table_row=1),
            dict(id='p2',text='Case A\t'+'important evidence. '*35,page=2,kind='table',
                 cells=[['Case A','important evidence. '*35]],table_row=2)]
    draft=documents.baseline(blocks,limit=100)
    chunks.validate(draft,blocks)
    row_chunks=[c for c in draft if '第 2 列' in c['content']]
    assert len(row_chunks)>2
    assert all(len(c['content'])<=100 for c in row_chunks)
    assert all({r['block_id'] for r in c['refs']}=={'p1','p2'} for c in row_chunks)
    assert all('第 2 列' in c['content'] for c in row_chunks)


def test_scanned_page_warning_cannot_be_bypassed_for_full_translation(monkeypatch):
    from reportlab.pdfgen import canvas
    data=io.BytesIO();pdf=canvas.Canvas(data)
    pdf.drawString(40,750,'Text page with enough extractable policy information for verification.')
    pdf.showPage();pdf.showPage();pdf.save()
    created=documents.create(data.getvalue(),'mixed-scan.pdf','application/pdf',{'language':'en'})
    assert any(w.startswith('OCR_REQUIRED: pages 2') for w in created['warnings'])
    request=ArtifactRequest(kind='translation',scope='document',source_ids=[created['id']],language='ja',
                            acknowledge_extraction_limits=True)
    with pytest.raises(HTTPException) as error:jobs.create(request)
    assert error.value.status_code==422


def test_passage_translation_ignores_ocr_on_other_pages_but_blocks_affected_page():
    from reportlab.pdfgen import canvas
    data=io.BytesIO();pdf=canvas.Canvas(data)
    pdf.drawString(40,750,'Human review is required before deploying municipal AI systems.')
    pdf.showPage();pdf.drawString(40,750,'Scan');pdf.showPage();pdf.save()
    created=documents.create(data.getvalue(),'mixed-passages.pdf','application/pdf',{'language':'en'})
    request=ArtifactRequest(kind='translation',scope='passage',source_ids=[created['id']],block_ids=['p1'],language='ja',acknowledge_extraction_limits=True)
    _, blocks=jobs.inputs(request,User('editor','editor@example.test'))
    assert len(blocks)==1 and blocks[0]['page']==1
    request.block_ids=['p2']
    with pytest.raises(HTTPException) as error:jobs.create(request)
    assert error.value.status_code==422
    request.block_ids=['nonexistent']
    with pytest.raises(HTTPException):jobs.create(request)


def test_answer_artifacts_use_only_original_cited_passages_and_enforce_acl(source):
    request=ArtifactRequest(kind='pdf',scope='answer',message_ids=['answer-1'],source_ids=[source['id']],source_passages={source['id']:['p2']},language='en')
    _, blocks=jobs.inputs(request,User('editor','editor@example.test'))
    assert [b['id'] for b in blocks]==['p2']
    assert blocks[0]['text']=='In 2026, 20 cases required review. No automatic approval is allowed.'
    with pytest.raises(HTTPException) as denied:jobs.inputs(request,User('other','other@example.test'))
    assert denied.value.status_code==404
    request.source_passages={source['id']:['unknown']}
    with pytest.raises(HTTPException):jobs.inputs(request,User('editor','editor@example.test'))
    request.source_passages={'unselected-document':['p2']}
    with pytest.raises(HTTPException):jobs.inputs(request,User('editor','editor@example.test'))


def test_search_snippets_match_original_paragraphs_without_guessing():
    blocks=[{'id':'p1','text':'Municipal AI requires human review before approval.'}, {'id':'p2','text':'The budget is 20 million dollars.'}, {'id':'p3','text':'Title'}]
    assert documents.cited_passages(blocks,'…Municipal <b>AI</b> requires human review\nbefore approval.…')==['p1']
    assert documents.cited_passages(blocks,'The budget is 20 million dollars. …')==['p2']
    assert documents.cited_passages(blocks,'An AI paraphrase without an exact passage')==[]
    assert documents.cited_passages(blocks,'Title')==[]


def test_publication_diff_localizes_metadata_without_changing_review_hash(source):
    doc=documents.get(source['id'])
    before=chunks.diff_hash(doc)
    assert 'Original range:' in chunks.diff(doc.id,'en')
    assert '原文範圍:' in chunks.diff(doc.id,'zh')
    assert 'Plage originale:' in chunks.diff(doc.id,'fr')
    assert chunks.diff_hash(doc)==before
    assert 'No automatic approval is allowed.' in chunks.diff(doc.id,'fr')


def test_snippet_spanning_pdf_paragraphs_locates_both_exact_originals():
    blocks=[{'id':'p1','text':'1. Municipal report: https://example.test/governance/responsible-use-of-generative-ai.html.'},
            {'id':'p2','text':'2. Public Office, Guidance to staff on use of\n generative AI (2026), https://example.test/guide.'},
            {'id':'p3','text':'Guidance for a different topic without matching content.'}]
    snippet='...governance/responsible-use-of-<b>generative-ai</b>.html. 2. Public Office, <b>Guidance</b> to staff on use of generative AI&nbsp;...'
    assert documents.cited_passages(blocks,snippet)==['p1','p2']
    assert '<b>' not in documents.plain_search_text(snippet)
    assert '&nbsp;' not in documents.plain_search_text(snippet)
