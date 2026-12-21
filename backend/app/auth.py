"""Local session authentication. Authorization beyond session identity is separate."""

import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditEvent, LoginSession, Membership, Tenant, User
from app.passwords import hash_password, needs_rehash, verify_password

router = APIRouter(prefix="/api/v1/session", tags=["session"])
COOKIE = "intentlock_session"
logger = logging.getLogger("intentlock.auth")


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    login: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=1024)
    tenant: str = Field(min_length=1, max_length=80)


class SessionOutput(BaseModel):
    user_id: UUID
    membership_id: UUID
    tenant_id: UUID
    tenant: str
    login: str
    roles: list[str]
    permissions: list[str]
    csrf_token: str


def secret() -> bytes:
    value = os.environ.get("SESSION_SECRET", "")
    if len(value) < 32 or value.startswith("CHANGE_ME"):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    return value.encode("utf-8")


def trusted_origin(request: Request) -> None:
    configured = os.getenv("AUTH_TRUSTED_ORIGIN", "http://127.0.0.1:3000")
    parsed = urlsplit(configured)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    if parsed.scheme == "http" and (
        os.getenv("APP_ENV", "development") != "development"
        or parsed.hostname not in ("127.0.0.1", "localhost")
    ):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    if request.headers.get("origin") != configured:
        raise HTTPException(status_code=403, detail="Request forbidden")
    if os.getenv(
        "APP_ENV", "development"
    ) != "development" and not configured.startswith("https://"):
        raise HTTPException(status_code=503, detail="Authentication unavailable")


def cookie_secure() -> bool:
    default = (
        "true"
        if os.getenv("AUTH_TRUSTED_ORIGIN", "http://127.0.0.1:3000").startswith(
            "https://"
        )
        else "false"
    )
    value = os.getenv("AUTH_COOKIE_SECURE", default).lower()
    if value not in ("true", "false") or (
        os.getenv("APP_ENV", "development") != "development" and value != "true"
    ):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    if default == "true" and value != "true":
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    return value == "true"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf(token: str) -> str:
    return hmac.new(
        secret(), ("csrf:" + token).encode("utf-8"), hashlib.sha256
    ).hexdigest()


class Limiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.entries = OrderedDict()
        self.clock = time.monotonic

    def check(self, login: str, source: str) -> int:
        key = secret()
        now = self.clock()
        limit = max(1, int(os.getenv("AUTH_RATE_LIMIT", "5")))
        window = max(1, int(os.getenv("AUTH_RATE_WINDOW_SECONDS", "60")))
        max_entries = max(2, int(os.getenv("AUTH_RATE_MAX_ENTRIES", "2048")))
        keys = [
            hmac.new(key, (prefix + value).encode(), hashlib.sha256).digest()
            for prefix, value in (("account:", login.casefold()), ("source:", source))
        ]
        with self.lock:
            for item in list(self.entries):
                if self.entries[item][1] <= now:
                    del self.entries[item]
            retry = max(
                (
                    max(0, int(self.entries[k][1] - now) + 1)
                    for k in keys
                    if k in self.entries and self.entries[k][0] >= limit
                ),
                default=0,
            )
            if retry:
                return retry
            for k in keys:
                count, expiry = self.entries.get(k, (0, now + window))
                self.entries[k] = (count + 1, expiry)
                self.entries.move_to_end(k)
            while len(self.entries) > max_entries:
                self.entries.popitem(last=False)
        return 0


limiter = Limiter()


def audit(db: Session, membership: Membership, reason: str, decision: str) -> None:
    db.add(
        AuditEvent(
            tenant_id=membership.tenant_id,
            actor_membership_id=membership.id,
            correlation_id=uuid4(),
            category="AUTHENTICATION",
            decision=decision,
            reason_code=reason,
            duration_ms=0,
            safe_metadata={"channel": "REST"},
        )
    )


def resolve(db: Session, token: str | None):
    if not token or len(token) > 256:
        return None
    row = db.execute(
        select(LoginSession, User, Membership, Tenant)
        .join(
            Membership,
            (Membership.id == LoginSession.membership_id)
            & (Membership.tenant_id == LoginSession.tenant_id)
            & (Membership.user_id == LoginSession.user_id),
        )
        .join(User, User.id == LoginSession.user_id)
        .join(Tenant, Tenant.id == LoginSession.tenant_id)
        .where(LoginSession.token_digest == digest(token))
    ).one_or_none()
    return row


def valid(row) -> bool:
    if row is None:
        return False
    session, user, membership, _ = row
    return (
        session.revoked_at is None
        and session.expires_at > datetime.now(timezone.utc)
        and user.active
        and membership.active
    )


def output(row, token: str, db: Session) -> SessionOutput:
    from app.authorization import grants

    _, user, membership, tenant = row
    roles, permissions = grants(db, membership)
    return SessionOutput(
        user_id=user.id,
        membership_id=membership.id,
        tenant_id=tenant.id,
        tenant=tenant.slug,
        login=user.login,
        roles=sorted(roles),
        permissions=sorted(permissions),
        csrf_token=csrf(token),
    )


@router.post("", response_model=SessionOutput)
def login(
    data: LoginInput,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    trusted_origin(request)
    secure = cookie_secure()
    secret()
    retry = limiter.check(
        data.login, request.client.host if request.client else "unknown"
    )
    if retry:
        logger.warning("authentication_throttled")
        raise HTTPException(
            status_code=429,
            detail="Authentication temporarily unavailable",
            headers={"Retry-After": str(retry)},
        )
    try:
        user = db.scalar(select(User).where(User.login == data.login))
        verified = verify_password(user.password_hash if user else None, data.password)
        membership = None
        if user is not None and verified:
            membership = db.scalar(
                select(Membership)
                .join(Tenant, Tenant.id == Membership.tenant_id)
                .where(Membership.user_id == user.id, Tenant.slug == data.tenant)
            )
        if (
            not user
            or not verified
            or not user.active
            or not membership
            or not membership.active
        ):
            logger.warning("authentication_failed")
            # Unauthenticated claims do not establish a trustworthy tenant for audit.
            if (
                user
                and verified
                and membership
                and (not user.active or not membership.active)
            ):
                audit(db, membership, "MEMBERSHIP_INACTIVE", "DENY")
                db.commit()
            raise HTTPException(status_code=401, detail="Invalid credentials")
        previous = resolve(db, request.cookies.get(COOKIE))
        if previous and previous[0].revoked_at is None:
            previous[0].revoked_at = datetime.now(timezone.utc)
            audit(db, previous[2], "SESSION_REVOKED", "ALLOW")
        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(data.password)
        token = secrets.token_urlsafe(32)
        current = LoginSession(
            tenant_id=membership.tenant_id,
            membership_id=membership.id,
            user_id=user.id,
            token_digest=digest(token),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=8),
        )
        db.add(current)
        audit(db, membership, "AUTH_SUCCESS", "ALLOW")
        audit(db, membership, "SESSION_CREATED", "ALLOW")
        db.flush()
        tenant = db.get(Tenant, membership.tenant_id)
        payload = output((current, user, membership, tenant), token, db)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="Authentication unavailable"
        ) from None
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
        max_age=28800,
    )
    response.headers["Cache-Control"] = "no-store"
    return payload


@router.get("", response_model=SessionOutput)
def current(request: Request, response: Response, db: Session = Depends(get_db)):
    secret()
    token = request.cookies.get(COOKIE)
    try:
        row = resolve(db, token)
        if not valid(row):
            if row and row[0].revoked_at is None:
                row[0].revoked_at = datetime.now(timezone.utc)
                reason = (
                    "SESSION_EXPIRED"
                    if row[0].expires_at <= datetime.now(timezone.utc)
                    else "MEMBERSHIP_INACTIVE"
                )
                audit(db, row[2], reason, "DENY")
                db.commit()
            raise HTTPException(status_code=401, detail="Authentication required")
        response.headers["Cache-Control"] = "no-store"
        return output(row, token, db)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="Authentication unavailable"
        ) from None


@router.delete("")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    trusted_origin(request)
    secure = cookie_secure()
    token = request.cookies.get(COOKIE)
    secret()
    try:
        row = resolve(db, token)
        if not valid(row):
            raise HTTPException(status_code=401, detail="Authentication required")
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied.isascii() or not hmac.compare_digest(supplied, csrf(token)):
            raise HTTPException(status_code=403, detail="Request forbidden")
        row[0].revoked_at = datetime.now(timezone.utc)
        audit(db, row[2], "SESSION_REVOKED", "ALLOW")
        audit(db, row[2], "LOGOUT", "ALLOW")
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="Authentication unavailable"
        ) from None
    response.delete_cookie(
        COOKIE, path="/", secure=secure, httponly=True, samesite="strict"
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "signed_out"}
