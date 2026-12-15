from contextlib import contextmanager

import pytest
from fastapi import HTTPException
from sqlalchemy import delete

from app.api.classification import Assignment, Node, assign, options, save_node
from app.services import classification, documents, store
from app.services.auth import User, current_user


@contextmanager
def as_admin():
    token = current_user.set(User('admin','admin@example.test'))
    try:
        yield
    finally:
        current_user.reset(token)


def node(kind, name, **kw):
    return save_node(Node(revision=options()['revision'],kind=kind,name=name,**kw))


def test_backfill_drive_and_manual_project_and_no_reseed():
    d = documents.create(b'Test text.', 'src.txt', 'text/plain', dict(
        language='en',project='自訂',
        source_path='台中市（甲老師）/逐字稿/src.txt',
        drive_locations=[dict(source_path='台中市/文件資料/src.txt')]))
    assert d['projects']==['自訂']
    assert len(d['folder_paths'])==2
    with store.session() as db:
        db.execute(delete(store.DocumentProject))
        db.execute(delete(store.DocumentFolder))
        assert classification.backfill(db,{'台中市':'city1','台中市/逐字稿':'drive1'}) == 1
        db.commit()
    with as_admin():
        cat = options()
        city = next(f for f in cat['folders'] if f['name']=='台中市')
        assert city['drive_folder_id']=='city1'
        child = next(f for f in cat['folders'] if f['drive_folder_id']=='drive1')
        assert child['path']==['台中市','逐字稿']
        node('folder','新目錄',id=child['id'])
        fresh=documents.list_documents()[0]
        assert ['新目錄'] in fresh['folder_paths']
        assert fresh['metadata']['source_path'].startswith('台中市（甲老師）')
        assign(d['id'],Assignment(revision=fresh['classification_revision'],folder_ids=[child['id']],project_ids=[]))
        store.initialize()
        fresh=documents.list_documents()[0]
        assert fresh['projects']==[] and fresh['folder_paths']==[['新目錄']]


def test_admin_only_and_prevent_lost_updates(source):
    with pytest.raises(HTTPException) as denied:
        options()
    assert denied.value.status_code==403
    with as_admin():
        before = options()
        root = before['folders'][0]
        node('project','第一案',city='新北市',description='訪談')
        cat=node('project','第二案')
        with pytest.raises(HTTPException) as stale:
            save_node(Node(kind='project',name='舊版',revision=before['revision']))
        assert stale.value.status_code==409
        ids = [p['id'] for p in cat['projects']]
        request=Assignment(revision=source['classification_revision'],folder_ids=[root['id']],project_ids=ids)
        updated=assign(source['id'],request)
        assert set(updated['projects'])=={'第一案','第二案'}
        with pytest.raises(HTTPException) as stale:
            assign(source['id'],request)
        assert stale.value.status_code==409
        with pytest.raises(HTTPException) as invalid:
            assign(source['id'],Assignment(revision=updated['classification_revision'],folder_ids=['missing'],project_ids=[]))
        assert invalid.value.status_code==422
        assert documents.list_documents()[0]['project_ids']==ids
        node('project','已改名',id=ids[0],city='台中市')
        assert '已改名' in documents.list_documents()[0]['projects']
        assert documents.get(source['id']).draft_revision==source['draft_revision']
    with pytest.raises(HTTPException) as denied:
        assign(source['id'],request)
    assert denied.value.status_code==403


def test_cycle_and_sibling_conflict(source):
    with as_admin():
        root = options()['folders'][0]
        cat = node('folder','訪談',parent_id=root['id'])
        child = next(f for f in cat['folders'] if f['parent_id'])
        for kwargs in [dict(id=root['id'],parent_id=child['id']),dict(parent_id=root['id'])]:
            with pytest.raises(HTTPException) as exc:
                node('folder','訪談',**kwargs)
            assert exc.value.status_code==409
        assert options()==cat


def test_upload_persists_multiple_links():
    with as_admin():
        node('folder','甲')
        node('folder','乙')
        node('project','一')
        data=node('project','二')
        selected=([f['id'] for f in data['folders']], [p['id'] for p in data['projects']])
        d=documents.create(b'New document.', 'a.txt','text/plain',{'language':'en'},selected=selected)
        assert len(d['folder_ids'])==len(d['projects'])==2
    token=current_user.set(User('reader','reader@example.test'))
    try:
        assert documents.list_documents()==[]
    finally:
        current_user.reset(token)
