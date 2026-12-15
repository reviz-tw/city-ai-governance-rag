"""Persistent library taxonomy. Original Drive metadata is only an import source."""
from collections import defaultdict
from hashlib import sha256
import json
import re
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.orm import load_only

from app.services import store
from app.services.library_projects import CASES, project_for


def lock(connection):
    # Serialize catalogue changes, including concurrent Cloud Run startup migrations.
    if connection.dialect.name == 'postgresql':
        connection.execute(text('SELECT pg_advisory_xact_lock(463120251215)'))


def _paths(metadata):
    locations = [metadata, *(metadata.get('drive_locations') or [])]
    for loc in locations:
        if not isinstance(loc, dict) or not isinstance(loc.get('source_path'), str):
            continue
        path = []
        for part in loc['source_path'].split('/')[:-1]:
            part = re.sub(r'[（(][^()（）]*老師[）)]$', '', part.strip()).strip()
            if part and not re.fullmatch(r'.{1,12}老師', part):
                path.append(part)
        if path:
            yield path


def _initial_projects(doc):
    meta = doc.metadata_json
    if isinstance(meta.get('project'), str):
        return [meta['project'].strip()] if meta['project'].strip() else []
    name = project_for(doc.title, meta)
    if not name and doc.shared:
        return ['跨城市共用資料']
    # A cross-case presentation can cover all three projects in the same city.
    if name == '高雄市 · 共用資料' and all(s in doc.title for s in ('燈塔','智慧客服','1999')):
        return ['高雄市 · '+label for label, _ in CASES['高雄市']]
    return [name] if name else []


def folder_path(folders, key):
    parts = []
    seen = set()
    while key:
        if key in seen or key not in folders:
            raise HTTPException(409, 'Invalid folder hierarchy')
        seen.add(key)
        folder = folders[key]
        parts.append(folder.name)
        key = folder.parent_id
    return parts[::-1]


def _project(db, projects, name):
    if name not in projects:
        city = name.partition(' · ')[0]
        project = store.Project(id=uuid4().hex, name=name, city=city if city in CASES else '')
        db.add(project)
        projects[name] = project
    return projects[name]


def backfill(db, drive_ids=None, document_id=None):
    """Seed only missing associations. Every managed document keeps at least one folder."""
    lock(db.connection())
    query = select(store.Document).options(load_only(
        store.Document.id, store.Document.title, store.Document.shared, store.Document.metadata_json
    )).where(~store.Document.id.in_(select(store.DocumentFolder.document_id)))
    if document_id is not None:
        query = query.where(store.Document.id == document_id)
    docs = list(db.scalars(query))
    if not docs and not drive_ids:
        return 0
    folders = {(f.parent_id, f.name): f for f in db.scalars(select(store.Folder))}
    projects = {p.name: p for p in db.scalars(select(store.Project))}

    def ensure_path(path, drive_id=None):
        parent = None
        for name in path:
            key = (parent, name)
            if key not in folders:
                folder = store.Folder(id=uuid4().hex, name=name, parent_id=parent)
                db.add(folder)
                db.flush([folder])
                folders[key] = folder
            parent = folders[key].id
        if drive_id:
            if folders[key].drive_folder_id not in (None, drive_id):
                raise ValueError('Drive folder mismatch')
            folders[key].drive_folder_id = drive_id
        return parent

    by_drive = {f.drive_folder_id:f for f in folders.values() if f.drive_folder_id}
    for path, drive_id in sorted((drive_ids or {}).items()):
        if drive_id not in by_drive:
            ensure_path(path.split('/'), drive_id)
    links = []
    for doc in docs:
        paths = list(_paths(doc.metadata_json))
        if not paths:
            city = str(doc.metadata_json.get('city') or '').replace('台','臺')
            paths = [[city.replace('臺','台'), '其他來源']] if city in CASES else [['其他來源']]
        for folder_id in {ensure_path(path) for path in paths}:
            links.append(store.DocumentFolder(document_id=doc.id, folder_id=folder_id))
        for name in _initial_projects(doc):
            project = _project(db, projects, name)
            links.append(store.DocumentProject(document_id=doc.id, project_id=project.id))
    db.flush()
    db.add_all(links)
    db.flush()
    return len(docs)


def signature(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def catalogue(db):
    folders = {f.id:f for f in db.scalars(select(store.Folder))}
    paths = {key:folder_path(folders, key) for key in folders}
    folder_rows = [dict(id=f.id, name=f.name, parent_id=f.parent_id, path=paths[f.id],
                        drive_folder_id=f.drive_folder_id) for f in folders.values()]
    projects = [dict(id=p.id, name=p.name, city=p.city, description=p.description)
                for p in db.scalars(select(store.Project).order_by(store.Project.name))]
    folder_rows.sort(key=lambda f:f['path'])
    data = dict(folders=folder_rows, projects=projects)
    return {**data, 'revision':signature(data)}


def assignments(db, ids):
    if not ids:
        return {}
    folders = {f.id:f for f in db.scalars(select(store.Folder))}
    paths = {key:folder_path(folders,key) for key in folders}
    by_folder = defaultdict(list)
    by_project = defaultdict(list)
    for did, fid in db.execute(select(store.DocumentFolder.document_id,store.DocumentFolder.folder_id)
                               .where(store.DocumentFolder.document_id.in_(ids))):
        by_folder[did].append(fid)
    for did, pid, name in db.execute(select(store.DocumentProject.document_id,store.Project.id,store.Project.name)
                                     .join(store.Project).where(store.DocumentProject.document_id.in_(ids))
                                     .order_by(store.Project.name)):
        by_project[did].append((pid,name))
    result = {}
    for did in ids:
        fids = sorted(by_folder[did], key=paths.get)
        names = [name for _, name in by_project[did]]
        data = dict(folder_ids=fids, folder_paths=[paths[key] for key in fids],
                    project_ids=[pid for pid,_ in by_project[did]], projects=names)
        result[did] = {**data, 'project':'、'.join(names), 'classification_revision':signature(data)}
    return result


def editable_document(db, user, document_id):
    from app.services.documents import can_read
    lock(db.connection())
    doc = db.scalar(select(store.Document).options(load_only(
        store.Document.id,store.Document.owner,store.Document.readers,store.Document.shared,
        store.Document.metadata_json)).where(store.Document.id == document_id).with_for_update())
    if not doc or not can_read(doc,user):
        raise HTTPException(404, 'Document not found')
    if not user.editor or not (user.admin or doc.owner == user.id):
        raise HTTPException(403, 'Document editing not permitted')
    return doc


def replace_links(db, doc, folder_ids, project_ids):
    folders, projects = set(folder_ids), set(project_ids)
    if not folders or not folders.issubset(db.scalars(select(store.Folder.id))):
        raise HTTPException(422, 'Invalid folder')
    if not projects.issubset(db.scalars(select(store.Project.id))):
        raise HTTPException(422, 'Invalid project')
    for model in (store.DocumentFolder, store.DocumentProject):
        db.execute(delete(model).where(model.document_id == doc.id))
    db.add_all(store.DocumentFolder(document_id=doc.id,folder_id=f) for f in folders)
    db.add_all(store.DocumentProject(document_id=doc.id,project_id=p) for p in projects)
    db.flush()
    return assignments(db,[doc.id])[doc.id]


def set_single_project(db, doc, name, previous):
    current = assignments(db,[doc.id])[doc.id]
    if current['project'] != previous or len(current['project_ids']) > 1:
        raise HTTPException(409,'Document changed')
    projects = {p.name:p for p in db.scalars(select(store.Project))}
    ids = [_project(db,projects,name).id] if name else []
    doc.metadata_json = {**doc.metadata_json, 'project':name}
    db.flush()
    replace_links(db,doc,current['folder_ids'],ids)
