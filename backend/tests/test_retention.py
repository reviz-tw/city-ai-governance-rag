import time
from types import SimpleNamespace
import pytest
from sqlalchemy import select
from google.cloud import storage
from google.api_core.exceptions import PreconditionFailed
from app.core.config import settings
from app.services import audit, retention, store


def old_audit(monkeypatch):
    real=time.time
    with monkeypatch.context() as patch:
        patch.setattr(audit.time,'time',lambda:real()-400*86400)
        return audit.record('test.retention',actor='operator')['id']


def archive_bucket(monkeypatch, locked=True, corrupt=False, already_exists=False):
    class Blob:
        name='audit/test.jsonl'
        payload=b''
        def upload_from_string(self,data,**kwargs):
            assert kwargs['if_generation_match']==0
            self.payload=data
            if already_exists:raise PreconditionFailed('exists')
        def download_as_bytes(self):return b'corrupt' if corrupt else self.payload
    blob=Blob()
    bucket=SimpleNamespace(retention_policy_locked=locked,retention_period=365*86400,
        iam_configuration=SimpleNamespace(public_access_prevention='enforced'),blob=lambda name:blob)
    monkeypatch.setattr(settings,'AUDIT_ARCHIVE_BUCKET','private-audit-test')
    monkeypatch.setattr(storage,'Client',lambda **kw:SimpleNamespace(get_bucket=lambda name:bucket))
    return blob


def test_unconfigured_archive_keeps_old_audit(monkeypatch):
    identifier=old_audit(monkeypatch)
    monkeypatch.setattr(settings,'AUDIT_ARCHIVE_BUCKET','')
    assert retention.archive_audit()['archived']==0
    with store.session() as db:assert db.get(store.AuditLog,identifier)


@pytest.mark.parametrize('locked,corrupt',[(False,False),(True,True)])
def test_unprotected_or_corrupt_archive_never_purges(monkeypatch,locked,corrupt):
    identifier=old_audit(monkeypatch);archive_bucket(monkeypatch,locked,corrupt)
    with pytest.raises(ValueError):retention.archive_audit()
    with store.session() as db:assert db.get(store.AuditLog,identifier)


@pytest.mark.parametrize('already_exists',[False,True])
def test_verified_archive_is_idempotent_and_keeps_recent_events(monkeypatch,already_exists):
    identifier=old_audit(monkeypatch);blob=archive_bucket(monkeypatch,already_exists=already_exists)
    recent=audit.record('test.recent')['id']
    assert retention.archive_audit()['archived']==1
    assert identifier.encode() in blob.payload
    assert retention.archive_audit()['archived']==0
    with store.session() as db:
        assert db.get(store.AuditLog,identifier) is None
        assert db.get(store.AuditLog,recent)


def test_changed_audit_refuses_archive(monkeypatch):
    identifier=old_audit(monkeypatch);archive_bucket(monkeypatch)
    with store.session() as db:
        db.get(store.AuditLog,identifier).actor='tampered';db.commit()
    with pytest.raises(ValueError,match='integrity'):retention.archive_audit()


def test_diagnostics_cleanup_does_not_remove_publications(monkeypatch,source):
    monkeypatch.setattr(settings,'AUDIT_ARCHIVE_BUCKET','')
    with store.session() as db:
        for name,age in [('old',31),('recent',1)]:
            db.add(store.TranslationDiagnostic(id=name,language='en',document_id=source['id'],chunk_id='c',payload={},created_at=time.time()-age*86400))
        db.add(store.Publication(id='publication',document_id=source['id'],version=1,chunks=[],operator='editor',created_at=time.time()-400*86400))
        db.commit()
    assert retention.cleanup()['diagnostics_deleted']==1
    with store.session() as db:
        assert db.get(store.TranslationDiagnostic,'old') is None
        assert db.get(store.TranslationDiagnostic,'recent')
        assert db.get(store.Publication,'publication')
