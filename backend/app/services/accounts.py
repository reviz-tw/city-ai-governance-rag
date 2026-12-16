"""Workspace admission and roles, independent of Google identity verification."""
import time
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from app.core.config import settings
from app.services import audit, store


def bootstrap():
    now = time.time()
    with store.session() as db:
        if not db.get(store.RegistrationPolicy, 1):
            db.add(store.RegistrationPolicy(id=1, enabled=settings.REGISTRATION_OPEN,
                allow_all=settings.REGISTRATION_OPEN, emails=[], domains=[], revision=1))
            db.commit()
        if db.get(store.AccountInitialization, 1):
            return
        admins = {s.strip().lower() for s in settings.ADMIN_EMAILS}
        editors = {s.strip().lower() for s in settings.EDITOR_EMAILS}
        emails = {s.strip().lower() for s in settings.LOGIN_ALLOWED_EMAILS} | admins | editors
        for email in emails:
            if email and not db.get(store.WorkspaceAccount, email):
                db.add(store.WorkspaceAccount(
                    email=email,
                    role='admin' if email in admins else 'editor' if email in editors else 'reader',
                    created_at=now,
                    last_active_at=now,
                    updated_at=now,
                    updated_by='system:bootstrap',
                ))
        db.add(store.AccountInitialization(id=1))
        db.commit()


def _is_idle(account: store.WorkspaceAccount, now: float) -> bool:
    max_idle_seconds = settings.ACCOUNT_MAX_IDLE_DAYS * 86400
    last_seen = account.last_active_at if account.last_active_at is not None else account.created_at
    if last_seen is None:
        return False
    return (now - last_seen) > max_idle_seconds


def _can_disable_account(db, account: store.WorkspaceAccount) -> bool:
    if account.role != 'admin':
        return True
    active_admins = list(db.scalars(
        select(store.WorkspaceAccount).where(
            store.WorkspaceAccount.active.is_(True),
            store.WorkspaceAccount.role == 'admin',
        )
    ))
    return len(active_admins) > 1


def disable_idle_accounts() -> list[str]:
    """Disable accounts exceeding ACCOUNT_MAX_IDLE_DAYS while preserving the last active admin."""
    now = time.time()
    disabled: list[str] = []
    with store.session() as db:
        accounts_list = list(db.scalars(
            select(store.WorkspaceAccount)
            .where(store.WorkspaceAccount.active.is_(True))
            .order_by(store.WorkspaceAccount.email)
            .with_for_update()
        ))
        for account in accounts_list:
            if _is_idle(account, now) and _can_disable_account(db, account):
                last_seen = account.last_active_at if account.last_active_at is not None else account.created_at
                account.active = False
                account.updated_at = now
                account.updated_by = 'system:idle-policy'
                from app.services.membership import revoke_access
                revoke_access(db, account.email)
                db.flush()
                disabled.append(account.email)
                audit.record(
                    'account.idle_disabled',
                    actor='system:idle-policy',
                    target=account.email,
                    details={'role': account.role, 'last_active_at': last_seen, 'max_idle_days': settings.ACCOUNT_MAX_IDLE_DAYS},
                )
        if disabled:
            db.commit()
    return disabled


def touch_login(email: str):
    now = time.time()
    norm = email.strip().lower()
    with store.session() as db:
        account = db.get(store.WorkspaceAccount, norm)
        if account and account.active:
            account.last_active_at = now
            db.commit()


def active_account(db, email):
    now = time.time()
    norm = email.strip().lower()
    account = db.get(store.WorkspaceAccount, norm)
    if not account or not account.active:
        return None
    if _is_idle(account, now) and _can_disable_account(db, account):
        last_seen = account.last_active_at if account.last_active_at is not None else account.created_at
        account.active = False
        account.updated_at = now
        account.updated_by = 'system:idle-policy'
        from app.services.membership import revoke_access
        revoke_access(db, account.email)
        db.commit()
        audit.record(
            'account.idle_disabled',
            actor='system:idle-policy',
            target=account.email,
            details={'role': account.role, 'last_active_at': last_seen, 'max_idle_days': settings.ACCOUNT_MAX_IDLE_DAYS},
        )
        return None
    if account.last_active_at is None or (now - account.last_active_at) >= 300:
        account.last_active_at = now
        db.commit()
    return account


def role_for(email):
    with store.session() as db:
        account = active_account(db, email)
        return account.role if account else None


def require_admin():
    from app.services.auth import require_user
    user = require_user()
    if not user.admin:
        audit.record('auth.admin.denied', actor=user.email, status='denied')
        raise HTTPException(403, 'Administrator role required')
    return user


class AccountInput(BaseModel):
    email: str = Field(max_length=320)
    role: Literal['reader', 'editor', 'admin'] = 'reader'
    active: bool = True

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value):
        import re
        value = value.strip().lower()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
            raise ValueError('Invalid email address')
        return value


class AccountUpdate(BaseModel):
    role: Literal['reader', 'editor', 'admin']
    active: bool


router = APIRouter(prefix='/api/accounts')


def serialize(account):
    return dict(
        email=account.email,
        role=account.role,
        active=account.active,
        created_at=account.created_at,
        last_active_at=account.last_active_at,
        updated_at=account.updated_at,
        updated_by=account.updated_by,
    )


@router.get('')
def list_accounts():
    require_admin()
    with store.session() as db:
        visible = select(store.WorkspaceAccount).where(
            store.WorkspaceAccount.deleted_at.is_(None)
        ).order_by(store.WorkspaceAccount.email)
        pending = {r.email: r for r in db.scalars(select(store.AccountRequest).where(
            store.AccountRequest.status == 'pending', store.AccountRequest.kind == 'register'
        ))}
        rows = []
        for account in db.scalars(visible):
            row = serialize(account)
            request = pending.get(account.email)
            if request:
                row['pending_request'] = {'id': request.id, 'kind': request.kind,
                    'reason': (request.result or {}).get('application_reason', '')}
            rows.append(row)
        return rows


@router.get('/{email}/login-history')
def login_history(email: str):
    require_admin()
    with store.session() as db:
        now = time.time()
        times = db.scalars(select(store.AuditLog.created_at).where(
            store.AuditLog.actor == email.strip().lower(), store.AuditLog.action == 'auth.login.succeeded',
            store.AuditLog.created_at.between(audit.login_history_start(now), now)
        ).order_by(store.AuditLog.created_at.desc()))
        return list(times)


@router.get('/audit-logs')
def get_audit_logs(limit: int = Query(100, ge=1, le=500), action: str | None = Query(None, max_length=80)):
    require_admin()
    return audit.list_logs(limit=limit, action=action)


@router.post('', status_code=201)
def create_account(body: AccountInput):
    actor = require_admin()
    now = time.time()
    with store.session() as db:
        account = db.get(store.WorkspaceAccount, body.email, with_for_update=True)
        if account is None:
            account = store.WorkspaceAccount(email=body.email)
            db.add(account)
        elif account.deleted_at is None:
            raise HTTPException(409, 'Account already exists')
        elif db.scalar(select(store.AccountRequest.id).where(
            store.AccountRequest.email == body.email, store.AccountRequest.status == 'processing'
        )):
            raise HTTPException(409, 'Personal data deletion is still processing')
        account.role, account.active = body.role, body.active
        account.created_at = account.last_active_at = account.updated_at = now
        account.updated_by = actor.email
        account.deleted_at = None
        db.commit()
        result = serialize(account)
    audit.record(
        'account.created',
        actor=actor.email,
        target=body.email,
        details={'role': body.role, 'active': body.active},
    )
    return result


def mutate(email, body=None):
    actor = require_admin()
    email = email.strip().lower()
    now = time.time()
    with store.session() as db:
        # Serialize administrator mutations to preserve at least one active admin.
        accounts = list(db.scalars(select(store.WorkspaceAccount).order_by(store.WorkspaceAccount.email).with_for_update()))
        account = next((a for a in accounts if a.email == email), None)
        if not account:
            raise HTTPException(404, 'Account not found')
        if account.deleted_at is not None:
            if body is None:
                return {'deleted': True}
            raise HTTPException(404, 'Account not found')
        previous_role, previous_active = account.role, account.active
        removing_admin = body is None or not body.active or body.role != 'admin'
        if account.active and account.role == 'admin' and removing_admin:
            if sum(a.active and a.role == 'admin' for a in accounts) <= 1:
                raise HTTPException(409, 'Keep at least one active administrator')
        if actor.email.lower() == email and removing_admin:
            raise HTTPException(409, 'Cannot remove your own access or administrator role')
        if body is None:
            # Retain a disabled admission tombstone so domain registration cannot
            # resurrect an administrator-removed account or orphan its identity.
            account.active = False
            account.deleted_at = now
            for request in db.scalars(select(store.AccountRequest).where(
                store.AccountRequest.email == email, store.AccountRequest.kind == 'register',
                store.AccountRequest.status == 'pending',
            )):
                request.status = 'cancelled'
            account.updated_at = now
            account.updated_by = actor.email
            result = {'deleted': True}
        else:
            account.role, account.active = body.role, body.active
            account.updated_at = now
            account.updated_by = actor.email
            if body.active:
                pending = db.scalar(select(store.AccountRequest).where(store.AccountRequest.email == email,
                    (store.AccountRequest.status == 'processing') | ((store.AccountRequest.kind == 'register') &
                    (store.AccountRequest.status == 'pending'))))
                if pending:
                    raise HTTPException(409, 'Review the pending account request before enabling access')
                account.last_active_at = now
            result = serialize(account)
        if body is None or not body.active:
            from app.services.membership import revoke_access
            revoke_access(db, email)
        db.commit()
    if body is None:
        audit.record(
            'account.deleted',
            actor=actor.email,
            target=email,
            details={'previous_role': previous_role, 'previous_active': previous_active},
        )
    else:
        action = 'account.deactivated' if previous_active and not body.active else 'account.updated'
        audit.record(
            action,
            actor=actor.email,
            target=email,
            details={
                'previous_role': previous_role,
                'role': body.role,
                'previous_active': previous_active,
                'active': body.active,
            },
        )
    return result


@router.patch('/{email}')
def update_account(email: str, body: AccountUpdate):
    return mutate(email, body)


@router.delete('/{email}')
def delete_account(email: str):
    return mutate(email)
