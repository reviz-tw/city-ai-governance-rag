"""Versioned consent, bounded registration and reviewable account requests."""
import hashlib
import json
import time
import uuid
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from app.services import accounts, audit, store

POLICY_BYTES = (Path(__file__).parent.parent / 'policies/account-v1.json').read_bytes()
POLICY = json.loads(POLICY_BYTES)
POLICY_HASH = hashlib.sha256(POLICY_BYTES).hexdigest()
router = APIRouter(prefix='/api')


@router.get('/auth/policies')
def policies():
    return {**POLICY, 'policy_hash': POLICY_HASH}


def current_consent(profile, account):
    return bool(
        account and profile and profile.consent_at and profile.consent_at >= account.created_at
        and profile.terms_version == POLICY['terms_version']
        and profile.privacy_version == POLICY['privacy_version']
    )


def admit_identity(info, terms, privacy, application_reason=''):
    """Only called after Google validation. No roles or subject accepted from client."""
    email, subject = info['email'].strip().lower(), info['sub']
    now = time.time()
    with store.session() as db:
        account = db.scalar(select(store.WorkspaceAccount).where(store.WorkspaceAccount.email == email).with_for_update())
        profile = db.get(store.AccountProfile, email)
        if profile and profile.subject != subject:
            raise HTTPException(403, 'Google identity does not match the registered account')
        other = db.scalar(select(store.AccountProfile).where(store.AccountProfile.subject == subject))
        if other and other.email != email:
            raise HTTPException(403, 'Google identity does not match the registered account')
        applying = not account or not account.active
        has_consent = current_consent(profile, account) and account.deleted_at is None
        if applying:
            if account:
                latest = db.scalar(select(store.AccountRequest).where(
                    store.AccountRequest.subject == subject, store.AccountRequest.kind != 'deactivate'
                ).order_by(store.AccountRequest.created_at.desc()))
                if latest and latest.kind == 'register' and latest.status == 'pending':
                    return {'access_status': 'pending', 'request': serialized_request(latest)}
                if latest and (latest.status == 'processing' or (
                    latest.status == 'rejected' and latest.kind == 'register' and account.deleted_at is None
                )):
                    return {'access_status': 'inactive', 'request': serialized_request(latest)}
            if not application_reason.strip():
                return {'access_status': 'application_required', 'email': email, 'policy': policies(),
                    'consent_required': not has_consent}
        if not terms and not privacy:
            if not has_consent:
                if applying:
                    raise HTTPException(428, 'Current terms and privacy consent required')
                return {'access_status': 'consent_required', 'email': email, 'policy': policies()}
        elif terms != POLICY['terms_version'] or privacy != POLICY['privacy_version']:
            raise HTTPException(428, 'Current terms and privacy consent required')
        if applying:
            if account is None:
                account = store.WorkspaceAccount(email=email, created_at=now)
                db.add(account)
            elif account.deleted_at is not None:
                account.created_at = now
                account.deleted_at = None
            account.role, account.active = 'reader', False
            account.updated_at, account.updated_by = now, 'system:consented-registration'
            registration = store.AccountRequest(id=uuid.uuid4().hex, email=email, subject=subject,
                kind='register', status='pending', created_at=now,
                result={'application_reason': application_reason.strip()})
            db.add(registration)
        if not profile:
            profile = store.AccountProfile(email=email, subject=subject, display_name='')
            db.add(profile)
        if not has_consent:
            db.add(store.AccountConsent(id=uuid.uuid4().hex, subject=subject, terms_version=terms,
                privacy_version=privacy, policy_hash=POLICY_HASH, accepted_at=now))
            profile.terms_version, profile.privacy_version, profile.consent_at = terms, privacy, now
        profile.display_name = str(info.get('name') or '')[:160]
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, 'Account changed; sign in again') from None
        return {'access_status': 'pending', 'request': serialized_request(registration)} if applying else {'generation': profile.session_generation}


def serialized_request(row):
    return {k: getattr(row, k) for k in ('id', 'email', 'kind', 'status', 'created_at', 'reviewed_at', 'reviewed_by', 'review_note', 'result')}


@router.get('/account')
def my_account():
    from app.services.auth import require_user
    user = require_user()
    with store.session() as db:
        account = db.get(store.WorkspaceAccount, user.email.lower())
        profile = db.get(store.AccountProfile, user.email.lower())
        return {
            'email': user.email, 'subject': user.id, 'display_name': profile.display_name if profile else '',
            'role': account.role, 'active': account.active, 'created_at': account.created_at,
            'last_active_at': account.last_active_at,
            'consents': [{'terms_version': r.terms_version, 'privacy_version': r.privacy_version,
                'policy_hash': r.policy_hash, 'accepted_at': r.accepted_at} for r in db.scalars(
                    select(store.AccountConsent).where(store.AccountConsent.subject == user.id).order_by(store.AccountConsent.accepted_at.desc()))],
            'requests': [serialized_request(r) for r in db.scalars(select(store.AccountRequest)
                .where(store.AccountRequest.subject == user.id, store.AccountRequest.kind != 'deactivate').order_by(store.AccountRequest.created_at.desc()))],
        }


class RequestInput(BaseModel):
    kind: Literal['delete_personal_data']


@router.post('/account/requests', status_code=201)
def submit_request(body: RequestInput):
    from app.services.auth import require_user
    user = require_user()
    with store.session() as db:
        db.scalar(select(store.WorkspaceAccount).where(store.WorkspaceAccount.email == user.email).with_for_update())
        pending = db.scalar(select(store.AccountRequest).where(store.AccountRequest.subject == user.id,
            store.AccountRequest.kind != 'deactivate', store.AccountRequest.status.in_(['pending', 'processing'])))
        if pending:
            raise HTTPException(409, 'An account request is already pending')
        row = store.AccountRequest(id=uuid.uuid4().hex, email=user.email, subject=user.id, kind=body.kind)
        db.add(row); db.commit()
        result = serialized_request(row)
    audit.record('account.request.created', actor=user.email, target=row.id, details={'kind': body.kind})
    return result


@router.delete('/account/requests/{request_id}')
def cancel_request(request_id: str):
    from app.services.auth import require_user
    user = require_user()
    with store.session() as db:
        row = db.scalar(select(store.AccountRequest).where(store.AccountRequest.id == request_id).with_for_update())
        if not row or row.subject != user.id or row.kind == 'deactivate':
            raise HTTPException(404, 'Request not found')
        if row.status != 'pending':
            raise HTTPException(409, 'Request has already been reviewed')
        row.status = 'cancelled'; db.commit()
    audit.record('account.request.cancelled', actor=user.email, target=request_id)
    return {'cancelled': True}


@router.get('/accounts/requests')
def list_requests(kind: Literal['delete_personal_data', 'register'] | None = None, pending_only: bool = False):
    accounts.require_admin()
    with store.session() as db:
        query = select(store.AccountRequest).where(store.AccountRequest.kind != 'deactivate')
        if kind:
            query = query.where(store.AccountRequest.kind == kind)
        if pending_only:
            query = query.where(store.AccountRequest.status == 'pending')
        return [serialized_request(r) for r in db.scalars(query.order_by(store.AccountRequest.created_at.desc()).limit(500))]


class ReviewInput(BaseModel):
    decision: Literal['approve', 'reject']
    note: str = Field(min_length=1, max_length=1000)

    @field_validator('note')
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError('A response is required')
        return value.strip()


@router.post('/accounts/requests/{request_id}/review')
def review_request(request_id: str, body: ReviewInput):
    actor = accounts.require_admin()
    with store.session() as db:
        all_accounts = list(db.scalars(select(store.WorkspaceAccount).order_by(store.WorkspaceAccount.email).with_for_update()))
        row = db.scalar(select(store.AccountRequest).where(store.AccountRequest.id == request_id).with_for_update())
        if not row or row.kind not in ('register', 'delete_personal_data'):
            raise HTTPException(404, 'Request not found')
        if row.status != 'pending':
            raise HTTPException(409, 'Request has already been reviewed')
        account = next((a for a in all_accounts if a.email == row.email), None)
        if body.decision == 'approve':
            if row.kind == 'register':
                if not account or account.deleted_at is not None:
                    raise HTTPException(409, 'Account no longer exists')
                account.active = True; account.role = 'reader'; account.last_active_at = time.time()
                account.updated_at = time.time(); account.updated_by = actor.email
                row.status = 'approved'
                row.reviewed_at = time.time(); row.reviewed_by = actor.email; row.review_note = body.note
                db.commit()
                audit.record('account.registration.approved', actor=actor.email, target=request_id)
                return serialized_request(row)
            if account and account.active and account.role == 'admin' and sum(a.active and a.role == 'admin' for a in all_accounts) <= 1:
                raise HTTPException(409, 'Keep at least one active administrator')
            if row.email == actor.email:
                raise HTTPException(409, 'Another administrator must review your request')
            if account:
                account.active = False; account.updated_at = time.time(); account.updated_by = actor.email
            revoke_access(db, row.email)
            row.status = 'processing'
        else:
            row.status = 'rejected'
        row.reviewed_at = time.time(); row.reviewed_by = actor.email; row.review_note = body.note
        db.commit()
    audit.record('account.request.reviewed', actor=actor.email, target=request_id, details={'decision': body.decision})
    if row.status == 'processing':
        process_deletion(request_id)
    with store.session() as db:
        return serialized_request(db.get(store.AccountRequest, request_id))


def revoke_access(db, email):
    profile = db.get(store.AccountProfile, email)
    if profile:
        profile.session_generation += 1
    db.execute(delete(store.MCPToken).where(store.MCPToken.email == email))


def process_deletion(request_id):
    """Idempotent cleanup; retain a durable pending record until objects are removed.

    Active work must finish before removal. Account remains disabled on failures.
    Documents/publications, audit and backup retention are deliberately separate.
    """
    with store.session() as db:
        row = db.scalar(select(store.AccountRequest).where(store.AccountRequest.id == request_id).with_for_update())
        if not row or row.status != 'processing':
            return
        account = db.get(store.WorkspaceAccount, row.email)
        if account and account.active:
            return  # Never delete data after an administrator has restored access.
        now = time.time()
        sessions = list(db.scalars(select(store.ChatSession).where(store.ChatSession.owner == row.subject).with_for_update()))
        jobs = list(db.scalars(select(store.Job).where(store.Job.owner == row.subject,
            store.Job.kind.in_(['chart', 'pdf', 'pptx', 'translation'])).with_for_update()))
        if any(s.busy_until > now for s in sessions) or any(j.status == 'running' and j.lease_until > now for j in jobs):
            return
        for job in jobs:
            store.delete_prefix(f'jobs/{job.id}/')
            db.delete(job)
        for saved in sessions:
            for model in (store.ChatTurn, store.ChatSummary):
                db.execute(delete(model).where(model.session_id == saved.id))
            db.delete(saved)
        profile = db.get(store.AccountProfile, row.email)
        if profile:
            profile.display_name = ''
        row.result = {'conversations_deleted': len(sessions), 'tasks_deleted': len(jobs),
            'retained': ['research_documents', 'publication_history', 'research_processing_tasks', 'admission_tombstone', 'consent_and_security_audit', 'backups', 'external_drive_copies']}
        row.status = 'completed'
        db.commit()
    audit.record('account.personal_data.deleted', actor='system:account-request', target=request_id,
        details={'conversations': len(sessions), 'tasks': len(jobs)})


def resume_deletions():
    with store.session() as db:
        ids = list(db.scalars(select(store.AccountRequest.id).where(store.AccountRequest.status == 'processing')))
    for request_id in ids:
        process_deletion(request_id)
