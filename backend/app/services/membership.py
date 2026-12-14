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


def admit_identity(info, terms, privacy):
    """Only called after Google validation. No roles or subject accepted from client."""
    email, subject = info['email'].strip().lower(), info['sub']
    now = time.time()
    with store.session() as db:
        account = db.scalar(select(store.WorkspaceAccount).where(store.WorkspaceAccount.email == email).with_for_update())
        if account and not account.active:
            profile = db.get(store.AccountProfile, email)
            if not profile or profile.subject != subject:
                raise HTTPException(403, 'This account is not enabled for this workspace')
            latest = db.scalar(select(store.AccountRequest).where(store.AccountRequest.subject == subject)
                .order_by(store.AccountRequest.created_at.desc()))
            return {'access_status': 'inactive', 'request': serialized_request(latest) if latest else None}
        if not account:
            rule = db.get(store.RegistrationPolicy, 1)
            if not rule or not rule.enabled or not (rule.allow_all or email in rule.emails or email.rsplit('@', 1)[-1] in rule.domains):
                audit.record('auth.access.denied', actor=email, status='denied')
                raise HTTPException(403, 'This account is not enabled for this workspace')
        profile = db.get(store.AccountProfile, email)
        if profile and profile.subject != subject:
            raise HTTPException(403, 'Google identity does not match the registered account')
        other = db.scalar(select(store.AccountProfile).where(store.AccountProfile.subject == subject))
        if other and other.email != email:
            raise HTTPException(403, 'Google identity does not match the registered account')
        has_consent = current_consent(profile, account)
        if not terms and not privacy:
            if not has_consent:
                return {'access_status': 'consent_required', 'email': email, 'policy': policies()}
        elif terms != POLICY['terms_version'] or privacy != POLICY['privacy_version']:
            raise HTTPException(428, 'Current terms and privacy consent required')
        is_new = account is None
        if is_new:
            account = store.WorkspaceAccount(email=email, role='reader', active=False, created_at=now,
                last_active_at=now, updated_at=now, updated_by='system:consented-registration')
            db.add(account)
            registration = store.AccountRequest(id=uuid.uuid4().hex, email=email, subject=subject,
                kind='register', status='pending', created_at=now)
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
        return {'access_status': 'pending', 'request': serialized_request(registration)} if is_new else {'generation': profile.session_generation}


class Rules(BaseModel):
    enabled: bool = False
    allow_all: bool = False
    emails: list[str] = Field(default_factory=list, max_length=1000)
    domains: list[str] = Field(default_factory=list, max_length=100)
    revision: int = Field(1, ge=1)

    @field_validator('emails')
    @classmethod
    def valid_emails(cls, values):
        return sorted({accounts.AccountInput(email=value).email for value in values})

    @field_validator('domains')
    @classmethod
    def valid_domains(cls, values):
        import re
        result = set()
        for value in values:
            value = value.strip().lower().encode('idna').decode('ascii')
            if len(value) > 253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}', value):
                raise ValueError('Enter an exact domain without wildcards')
            result.add(value)
        return sorted(result)


@router.get('/accounts/registration-policy')
def registration_policy():
    accounts.require_admin()
    with store.session() as db:
        row = db.get(store.RegistrationPolicy, 1)
        return {k: getattr(row, k) for k in Rules.model_fields} if row else Rules().model_dump()


@router.put('/accounts/registration-policy')
def update_policy(body: Rules):
    actor = accounts.require_admin()
    with store.session() as db:
        # Serialize with all other account administration operations.
        list(db.scalars(select(store.WorkspaceAccount).order_by(store.WorkspaceAccount.email).with_for_update()))
        row = db.get(store.RegistrationPolicy, 1)
        if body.revision != (row.revision if row else 1):
            raise HTTPException(409, 'Registration policy changed; reload')
        if row is None:
            row = store.RegistrationPolicy(id=1)
            db.add(row)
        for key, value in body.model_dump().items():
            setattr(row, key, value)
        row.revision += 1
        db.commit()
    audit.record('account.registration_policy.updated', actor=actor.email,
        details={'enabled': body.enabled, 'allow_all': body.allow_all, 'email_count': len(body.emails), 'domain_count': len(body.domains)})
    return registration_policy()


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
                .where(store.AccountRequest.subject == user.id).order_by(store.AccountRequest.created_at.desc()))],
        }


class RequestInput(BaseModel):
    kind: Literal['deactivate', 'delete_personal_data']


@router.post('/account/requests', status_code=201)
def submit_request(body: RequestInput):
    from app.services.auth import require_user
    user = require_user()
    with store.session() as db:
        db.scalar(select(store.WorkspaceAccount).where(store.WorkspaceAccount.email == user.email).with_for_update())
        pending = db.scalar(select(store.AccountRequest).where(store.AccountRequest.subject == user.id,
            store.AccountRequest.status.in_(['pending', 'processing'])))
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
        if not row or row.subject != user.id:
            raise HTTPException(404, 'Request not found')
        if row.status != 'pending':
            raise HTTPException(409, 'Request has already been reviewed')
        row.status = 'cancelled'; db.commit()
    audit.record('account.request.cancelled', actor=user.email, target=request_id)
    return {'cancelled': True}


@router.get('/accounts/requests')
def list_requests():
    accounts.require_admin()
    with store.session() as db:
        return [serialized_request(r) for r in db.scalars(select(store.AccountRequest).order_by(store.AccountRequest.created_at.desc()).limit(500))]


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
        if not row:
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
            row.status = 'processing' if row.kind == 'delete_personal_data' else 'approved'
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
