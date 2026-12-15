"""Management endpoints for the library taxonomy, separate from chunk editing."""
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.services import accounts, audit, classification as taxonomy, store

router = APIRouter(prefix='/api')


class Assignment(BaseModel):
    revision: str
    folder_ids: list[str] = Field(min_length=1, max_length=250)
    project_ids: list[str] = Field(max_length=250)


class Node(BaseModel):
    revision: str
    kind: Literal['folder','project']
    id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    parent_id: str | None = None
    city: str = Field(default='', max_length=100)
    description: str = Field(default='', max_length=4000)


@router.get('/classification')
def options():
    accounts.require_admin()
    with store.session() as db:
        return taxonomy.catalogue(db)


@router.post('/classification')
def save_node(body: Node):
    user = accounts.require_admin()
    name = body.name.strip()
    folder = body.kind == 'folder'
    if not name or (folder and '/' in name) or (not folder and len(name)>120):
        raise HTTPException(422, 'Invalid classification name')
    with store.session() as db:
        taxonomy.lock(db.connection())
        if taxonomy.catalogue(db)['revision'] != body.revision:
            raise HTTPException(409, 'Classification changed')
        model = store.Folder if folder else store.Project
        node = db.get(model,body.id) if body.id else model(id=uuid4().hex)
        if node is None:
            raise HTTPException(404, 'Classification not found')
        if folder:
            folders = {f.id:f for f in db.scalars(select(store.Folder))}
            if body.parent_id is not None and body.parent_id not in folders:
                raise HTTPException(422, 'Invalid parent')
            node.parent_id = body.parent_id
            folders[node.id] = node
            taxonomy.folder_path(folders,node.id)
        else:
            node.city, node.description = body.city.strip(), body.description.strip()
        node.name = name
        db.add(node)
        try:
            db.flush()
            result = taxonomy.catalogue(db)
            db.commit()
        except IntegrityError:
            raise HTTPException(409, 'Duplicate classification name')
    audit.record('classification.updated' if body.id else 'classification.created',
                 actor=user.email, target=node.id, details={'kind':body.kind})
    return result


@router.patch('/library/{document_id}/classification')
def assign(document_id: str, body: Assignment):
    user = accounts.require_admin()
    with store.session() as db:
        doc = taxonomy.editable_document(db,user,document_id)
        current = taxonomy.assignments(db,[doc.id])[doc.id]
        if current['classification_revision'] != body.revision:
            raise HTTPException(409,'Classification changed')
        result = taxonomy.replace_links(db,doc,body.folder_ids,body.project_ids)
        db.commit()
    audit.record('document.classified',actor=user.email,target=document_id,
                 details={'folder_ids':result['folder_ids'],'project_ids':result['project_ids']})
    return result
