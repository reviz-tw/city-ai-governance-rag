"""Private durable conversations and auditable context snapshots."""
import json
import re
import time
import uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, delete, update, exists
from app.services import store, gemini, rag_timing
from app.core.config import settings
from app.services.auth import require_user
from app.services.context import ResearchContext, HistoryMessage, clip

router = APIRouter(prefix='/api/sessions')


def owned(db, session_id, owner):
    saved = db.get(store.ChatSession, session_id)
    if not saved or saved.owner != owner:
        raise HTTPException(404, 'Conversation not found')
    return saved


def turns(db, session_id):
    return list(db.scalars(select(store.ChatTurn).where(store.ChatTurn.session_id == session_id).order_by(store.ChatTurn.sequence)))


_CITATION_GROUP = re.compile(r'\[(?:citation[_:]\s*)?\d+(?:\s*,\s*(?:citation[_:]\s*)?\d+)*\]', re.I)


def current_references(db, saved_turns):
    """Resolve library IDs once per conversation, retaining the historical citation numbers."""
    document_ids = {source['document_id'] for turn in saved_turns for source in turn.sources
                    if source.get('document_id')}
    missing = document_ids - set(db.scalars(select(store.Document.id).where(
        store.Document.id.in_(document_ids)))) if document_ids else set()
    views = {}
    for turn in saved_turns:
        kept, removed = [], set()
        for position, source in enumerate(turn.sources, 1):
            if source.get('document_id') in missing:
                removed.add(source.get('citation_id', position))
            else:
                kept.append(source)

        def strip_removed(match):
            ids = [int(value) for value in re.findall(r'\d+', match.group())]
            if removed.isdisjoint(ids):
                return match.group()
            remaining = [str(value) for value in ids if value not in removed]
            return '[' + ', '.join(remaining) + ']' if remaining else ''

        answer = _CITATION_GROUP.sub(strip_removed, turn.answer) if removed else turn.answer
        views[turn.id] = (answer, kept)
    return views


def summaries(db, session_id):
    return list(db.scalars(select(store.ChatSummary).where(store.ChatSummary.session_id == session_id).order_by(store.ChatSummary.through_sequence)))


class SummaryText(BaseModel):
    text: str = Field(min_length=1, max_length=6000)


@router.post('', status_code=201)
def create_session():
    user = require_user()
    with store.session() as db:
        saved = store.ChatSession(id=uuid.uuid4().hex, owner=user.id)
        db.add(saved); db.commit()
        return {'id': saved.id, 'title': saved.title}


@router.get('')
def list_sessions():
    user = require_user()
    with store.session() as db:
        has_turns = exists().where(store.ChatTurn.session_id == store.ChatSession.id)
        return [dict(id=s.id,title=s.title,updated_at=s.updated_at,
                     default_title=not populated and s.title == '新對話')
                for s,populated in db.execute(select(store.ChatSession,has_turns)
                    .where(store.ChatSession.owner == user.id).order_by(store.ChatSession.updated_at.desc()))]


@router.get('/{session_id}')
def read_session(session_id: str):
    user = require_user()
    with store.session() as db:
        saved = owned(db,session_id,user.id)
        messages=[]
        saved_turns=turns(db,session_id)
        references = current_references(db, saved_turns)
        for t in saved_turns:
            answer, sources = references[t.id]
            timestamp=time.strftime('%H:%M',time.localtime(t.created_at))
            status='interrupted' if t.status=='running' and saved.busy_until<=time.time() else t.status
            messages.extend([dict(id=t.id+'-user',role='user',content=t.question,timestamp=timestamp),
                dict(id=t.id,role='assistant',content=answer,citations=sources,timestamp=timestamp,
                     response_language=t.response_language,status=status,
                     **({'error':'回答未完成，可重新提問。'} if status!='completed' else {}))])
        return dict(id=saved.id,title=saved.title,messages=messages,summaries=[dict(
            id=s.id,text=s.text,through_sequence=s.through_sequence,source_turn_ids=s.source_turn_ids,
            method=s.method,created_at=s.created_at,source_turns=[dict(id=t.id,sequence=t.sequence,question=t.question,answer=references[t.id][0]) for t in saved_turns if t.id in s.source_turn_ids]) for s in summaries(db,session_id)])


class ExcerptTranslation(BaseModel):
    language: str = Field(min_length=1, max_length=20)


@router.post('/{session_id}/turns/{turn_id}/citations/{citation_id}/translation')
def translate_saved_excerpt(session_id: str, turn_id: str, citation_id: int, body: ExcerptTranslation):
    from app.services import translations
    from app.services.languages import detect, normalize_language
    from app.services.gemini_translation import GeminiTranslator
    user = require_user()
    with store.session() as db:
        owned(db, session_id, user.id)
        turn = db.get(store.ChatTurn, turn_id)
        if not turn or turn.session_id != session_id:
            raise HTTPException(404, 'Saved citation not found')
        citation = next((item for item in turn.sources if item.get('citation_id') == citation_id), None)
        if not citation or not citation.get('snippet'):
            raise HTTPException(404, 'Saved citation not found')
        if citation.get('document_id'):
            from app.services import documents
            documents.get(citation['document_id'], user)
        excerpt = citation['snippet']
        try:
            source = normalize_language(citation.get('language') or detect(excerpt))
            target = normalize_language(body.language)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if source == target:
            return {'text': excerpt}
        if settings.TRANSLATION_RUNTIME != 'gemini':
            raise HTTPException(503, 'Saved excerpt translation requires the Gemini runtime')
        translations.reserve_translation(db, user.id, time.time())
        db.commit()
    try:
        return {'text': GeminiTranslator().translate(excerpt, source, target)}
    except translations.TranslationError:
        raise HTTPException(422, 'Saved excerpt translation failed validation') from None


class Rename(BaseModel):
    title: str = Field(min_length=1,max_length=160)


@router.patch('/{session_id}')
def rename_session(session_id: str, body: Rename):
    with store.session() as db:
        saved=owned(db,session_id,require_user().id)
        saved.title=body.title; db.commit()
        return {'title':saved.title}


@router.delete('/{session_id}')
def delete_session(session_id: str):
    with store.session() as db:
        saved=owned(db,session_id,require_user().id)
        if saved.busy_until>time.time():
            raise HTTPException(409,'Conversation is generating an answer')
        for model in (store.ChatTurn,store.ChatSummary):
            db.execute(delete(model).where(model.session_id==session_id))
        db.delete(saved); db.commit()
        return {'deleted':True}


def begin(session_id, question):
    user=require_user()
    with store.session() as db:
        saved=owned(db,session_id,user.id)
        now=time.time()
        acquired=db.execute(update(store.ChatSession).where(store.ChatSession.id==session_id,
            store.ChatSession.busy_until<=now).values(busy_until=now+600))
        if acquired.rowcount!=1:
            raise HTTPException(409,'Conversation is generating an answer')
        previous=turns(db,session_id)
        for t in previous:
            if t.status=='running': t.status='interrupted'
        history=[]
        snapshots=summaries(db,session_id)
        latest=snapshots[-1] if snapshots else None
        recent = [t for t in previous if t.status == 'completed' and (not latest or t.sequence > latest.through_sequence)]
        references = current_references(db, recent)
        for t in recent:
            answer, sources = references[t.id]
            history.extend([HistoryMessage(id=t.id+'-user',role='user',content=t.question[:12000]),
                HistoryMessage(id=t.id,role='assistant',content=answer[:12000],
                    source_ids=[s.get('document_id','') for s in sources][:20],response_language=t.response_language)])
        turn=store.ChatTurn(id=uuid.uuid4().hex,session_id=session_id,sequence=len(previous)+1,question=question)
        db.add(turn)
        if not previous: saved.title=question[:160]
        saved.updated_at=now
        db.commit()
        return turn.id, ResearchContext(history=history[-12:],summary=latest.text if latest else '',city=saved.city,persisted=True)


def finish(session_id, turn_id, answer, sources, language, city, status):
    with store.session() as db:
        saved=db.get(store.ChatSession,session_id)
        turn=db.get(store.ChatTurn,turn_id)
        if not saved or not turn: return
        if db.scalar(select(store.ChatTurn.id).where(store.ChatTurn.session_id==session_id,store.ChatTurn.sequence>turn.sequence).limit(1)):
            return
        turn.answer,turn.sources,turn.response_language,turn.status=answer,sources,language,status
        if status=='completed': saved.city=city
        saved.updated_at=time.time()
        db.commit()
        completed=[t for t in turns(db,session_id) if t.status=='completed']
        older=completed[:-3]
        snapshots=summaries(db,session_id)
        if older and (not snapshots or older[-1].sequence>snapshots[-1].through_sequence):
            previous=snapshots[-1] if snapshots else None
            new=[t for t in older if not previous or t.sequence>previous.through_sequence]
            payload=dict(previous_summary=previous.text if previous else '',turns=[dict(
                id=t.id,question=t.question,unverified_answer=clip(t.answer,3000),sources=t.sources) for t in new])
            # Incremental extractive summaries are durable and traceable without
            # a second generation call blocking delivery of the completed answer.
            method='extractive-v2'
            lines=[f'[turn:{t.id}] 使用者：{clip(t.question,500)}\n未驗證回答：{clip(t.answer,250)}' for t in new]
            text=clip(previous.text if previous else '',3000)+'\n'+clip('\n'.join(lines),2500)
            ids=(previous.source_turn_ids if previous else [])+[t.id for t in new]
            db.add(store.ChatSummary(id=uuid.uuid4().hex,session_id=session_id,
                through_sequence=older[-1].sequence,text=clip(text,5900),source_turn_ids=ids,
                method=method+':'+settings.GEMINI_CHAT_MODEL if method=='model-v1' else method))
        saved.busy_until=0
        db.commit()


def stream(session_id, turn_id, upstream):
    answer='';sources=[];language=None;city=None;status='interrupted';checkpoint=0
    try:
        for frame in upstream:
            payload=json.loads(frame.removeprefix('data: ').strip())
            if payload['type']=='chunk': answer+=payload['text']
            elif payload['type']=='sources':
                payload['turn_id'] = turn_id
                frame = 'data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n'
                sources=payload['sources'];language=payload.get('response_language');city=payload.get('context_city')
            elif payload['type']=='done': status=payload.get('status','completed')
            if payload['type']=='sources' or (time.time()-checkpoint>=2 and payload['type']!='done'):
                checkpoint_started=time.monotonic()
                with store.session() as db:
                    db.execute(update(store.ChatSession).where(store.ChatSession.id==session_id).values(busy_until=time.time()+600))
                    db.execute(update(store.ChatTurn).where(store.ChatTurn.id==turn_id).values(answer=answer,sources=sources,response_language=language))
                    db.commit()
                rag_timing.record_since('conversation_checkpoint',checkpoint_started)
                checkpoint=time.time()
            # Save before delivering done, so a successful response is already durable.
            if payload['type']=='done':
                with rag_timing.span('conversation_finish'):
                    finish(session_id,turn_id,answer,sources,language,city,status)
            yield frame
    finally:
        if hasattr(upstream,'close'): upstream.close()
        if status=='interrupted': finish(session_id,turn_id,answer,sources,language,city,status)
