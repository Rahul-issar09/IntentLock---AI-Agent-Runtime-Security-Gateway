"""Tenant and team scoped read-only case API."""

import logging
from time import perf_counter_ns
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.authorization import (
    Decision,
    Principal,
    case_scope,
    record,
    require_permission,
)
from app.database import get_db
from app.models import InternalNote, SupportCase
from app.resource_schemas import PublicCase

router = APIRouter(prefix="/api/v1/cases", tags=["cases"])
logger = logging.getLogger("intentlock.authorization")


class CasePage(BaseModel):
    items: list[PublicCase]
    next_cursor: UUID | None


def finish(db: Session, principal: Principal, decision: Decision, started: int):
    record(db, principal, decision, started)
    db.commit()


@router.get("", response_model=CasePage)
def list_cases(
    response: Response,
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    cursor: UUID | None = None,
    principal: Principal = Depends(require_permission("cases.read")),
    db: Session = Depends(get_db),
):
    started = getattr(request.state, "authorization_started", perf_counter_ns())
    try:
        stmt = (
            select(SupportCase)
            .where(*case_scope(principal))
            .order_by(SupportCase.id)
            .limit(limit + 1)
        )
        if cursor is not None:
            stmt = stmt.where(SupportCase.id > cursor)
        rows = list(db.scalars(stmt))
        more = len(rows) > limit
        items = [PublicCase.model_validate(row) for row in rows[:limit]]
        finish(db, principal, Decision(True, "READ_OK"), started)
        response.headers["Cache-Control"] = "no-store"
        return CasePage(items=items, next_cursor=items[-1].id if more else None)
    except SQLAlchemyError:
        db.rollback()
        logger.warning("authorization_unavailable")
        raise HTTPException(
            status_code=503, detail="Authorization unavailable"
        ) from None


@router.get("/{case_id}", response_model=PublicCase)
def get_case(
    case_id: UUID,
    response: Response,
    request: Request,
    principal: Principal = Depends(require_permission("cases.read")),
    db: Session = Depends(get_db),
):
    started = getattr(request.state, "authorization_started", perf_counter_ns())
    try:
        case = db.scalar(
            select(SupportCase).where(SupportCase.id == case_id, *case_scope(principal))
        )
        if case is None:
            finish(db, principal, Decision(False, "OUT_OF_SCOPE"), started)
            raise HTTPException(status_code=404, detail="Not found")
        has_notes = db.scalar(
            select(
                select(1)
                .select_from(InternalNote)
                .where(
                    InternalNote.tenant_id == principal.tenant_id,
                    InternalNote.case_id == case.id,
                )
                .exists()
            )
        )
        result = PublicCase.model_validate(case)
        finish(
            db,
            principal,
            Decision(True, "READ_FILTERED" if has_notes else "READ_OK"),
            started,
        )
        response.headers["Cache-Control"] = "no-store"
        return result
    except SQLAlchemyError:
        db.rollback()
        logger.warning("authorization_unavailable")
        raise HTTPException(
            status_code=503, detail="Authorization unavailable"
        ) from None
