"""Bounded diagnostic retention and verified immutable audit archiving.

Publication/history tables are deliberately never pruned here.
Audit DB records remain intact if no compliant archive is configured.
"""
import hashlib
import json
import time
from datetime import datetime, timezone
from sqlalchemy import delete, select
from app.core.config import settings
from app.services import audit, store


def entry(row):
    return dict(id=row.id, timestamp_utc=datetime.fromtimestamp(row.created_at, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        created_at=round(row.created_at, 6), action=row.action, actor=row.actor, target=row.target,
        status=row.status, source_ip=row.source_ip, path=row.path, details=row.details)


def archive_audit():
    if not settings.AUDIT_ARCHIVE_BUCKET:
        return {'archived': 0, 'status': 'archive_not_configured_records_retained'}
    now = time.time()
    cutoff = now - settings.AUDIT_RETENTION_DAYS * 86400
    with store.session() as db:
        rows = list(db.scalars(select(store.AuditLog).where(store.AuditLog.created_at < cutoff,
            (store.AuditLog.action != 'auth.login.succeeded') | (store.AuditLog.created_at < audit.login_history_start(now)))
            .order_by(store.AuditLog.created_at, store.AuditLog.id).limit(1000)))
    if not rows:
        return {'archived': 0, 'status': 'nothing_due'}
    data = []
    for row in rows:
        value = entry(row)
        digest = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if digest != row.entry_hash:
            raise ValueError('Audit integrity check failed; records retained')
        data.append(json.dumps({**value, 'entry_hash': digest}, ensure_ascii=False, sort_keys=True))
    payload = ('\n'.join(data) + '\n').encode('utf-8')
    content_hash = hashlib.sha256(payload).hexdigest()
    from google.cloud import storage
    from google.api_core.exceptions import PreconditionFailed
    bucket = storage.Client(project=settings.GCP_PROJECT_ID).get_bucket(settings.AUDIT_ARCHIVE_BUCKET)
    if not bucket.retention_policy_locked or (bucket.retention_period or 0) < settings.AUDIT_RETENTION_DAYS * 86400:
        raise ValueError('Audit archive requires a locked retention policy covering the retention period')
    if bucket.iam_configuration.public_access_prevention != 'enforced':
        raise ValueError('Audit archive requires enforced public access prevention')
    blob = bucket.blob(f'audit/{content_hash}.jsonl')
    try:
        blob.upload_from_string(payload, content_type='application/x-ndjson', if_generation_match=0)
    except PreconditionFailed:
        # Retries reuse the identical immutable object; never overwrite it.
        pass
    restored = blob.download_as_bytes()
    if hashlib.sha256(restored).hexdigest() != content_hash:
        raise ValueError('Audit archive verification failed; records retained')
    with store.session() as db:
        removed = 0
        for row in rows:
            removed += db.execute(delete(store.AuditLog).where(store.AuditLog.id == row.id,
                store.AuditLog.entry_hash == row.entry_hash, store.AuditLog.created_at < cutoff)).rowcount
        db.commit()
    audit.record('audit.archived', actor='system:retention', target=blob.name,
        details={'records': removed, 'sha256': content_hash, 'bucket': settings.AUDIT_ARCHIVE_BUCKET})
    return {'archived': removed, 'status': 'verified', 'sha256': content_hash}


def cleanup():
    cutoff = time.time() - settings.TRANSLATION_DIAGNOSTIC_RETENTION_DAYS * 86400
    with store.session() as db:
        removed = db.execute(delete(store.TranslationDiagnostic).where(store.TranslationDiagnostic.created_at < cutoff)).rowcount
        db.commit()
    return {'diagnostics_deleted': removed, 'audit': archive_audit()}
