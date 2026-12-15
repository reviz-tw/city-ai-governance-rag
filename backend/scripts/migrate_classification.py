"""Seed and verify the existing document catalogue in one PostgreSQL transaction.

Run with PYTHONPATH=backend and the configured database. Optional --drive-map
is a JSON object of normalized folder paths to Drive IDs. Default is dry run.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from sqlalchemy import select, text
from app.services import classification, store


def migrate(drive_ids, apply=False):
    engine = store.engine()
    if engine.dialect.name != 'postgresql':
        raise ValueError('Use store.initialize for local SQLite')
    with engine.connect() as conn, conn.begin() as transaction:
        classification.lock(conn)
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        tables = [model.__table__ for model in (
            store.Folder, store.Project, store.DocumentFolder, store.DocumentProject)]
        store.Base.metadata.create_all(conn,tables=tables)
        from sqlalchemy.orm import Session
        with Session(bind=conn) as db:
            seeded = classification.backfill(db,drive_ids)
            docs = db.execute(select(store.Document.id,store.Document.shared,store.Document.published_version,
                                     store.Document.metadata_json['project'].as_string())).all()
            assignments = classification.assignments(db,[d[0] for d in docs])
            catalogue = classification.catalogue(db)
            if not set(drive_ids.values()).issubset({f['drive_folder_id'] for f in catalogue['folders']}):
                raise ValueError('Drive ID coverage incomplete')
            if any(not a['folder_ids'] for a in assignments.values()):
                raise ValueError('Missing folders')
            if seeded == len(docs) and any(p is not None and assignments[key]['project'] != p.strip()
                                           for key,_,_,p in docs):
                raise ValueError('Manual assignment changed')
            shared = [assignments[key] for key,visible,v,_ in docs if visible and v]
            print(json.dumps(dict(mode='apply' if apply else 'preview', seeded=seeded, documents=len(docs),
                  folders=len(catalogue['folders']), projects=len(catalogue['projects']),
                  shared_published=len(shared),folder_counts=Counter(len(d['folder_ids']) for d in shared),
                  project_counts=Counter(len(d['project_ids']) for d in shared),
                  distribution=Counter(p for d in shared for p in d['projects'])),ensure_ascii=False))
            if classification.backfill(db,drive_ids):
                raise ValueError('Backfill not idempotent')
            if apply:
                db.commit()
        if not apply:
            transaction.rollback()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--drive-map',type=Path)
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    migrate(json.loads(args.drive_map.read_text()) if args.drive_map else {},args.apply)
