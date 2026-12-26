"""Scoped review snapshots. API workers never open repositories or execute submitted code."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import require_current_project, require_role
from app.core.db.session import get_db
from app.core.models.code_health import CodeReview
from app.core.models.organization import OrganizationMember, Role
from app.core.models.project import Project
from app.domains.code_health.signals import Snapshot, rank

router = APIRouter()
Scope = Annotated[Project, Depends(require_current_project)]
Db = Annotated[AsyncSession, Depends(get_db)]


def reviews(project: Project):
    return (
        select(CodeReview)
        .where(CodeReview.project_id == project.id)
        .order_by(CodeReview.created_at.desc(), CodeReview.id.desc())
    )


@router.post("", status_code=201)
async def publish_review(
    signals: Snapshot,
    project: Scope,
    db: Db,
    _engineer: Annotated[OrganizationMember, Depends(require_role(Role.ENGINEER))],
):
    result = rank(signals)
    # Serialize replacement and retention only within this project.
    await db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    previous_ids = list(await db.scalars(reviews(project).with_only_columns(CodeReview.id)))
    if len(previous_ids) > 1:
        await db.execute(
            delete(CodeReview).where(
                CodeReview.project_id == project.id, CodeReview.id.in_(previous_ids[1:])
            )
        )
    record = CodeReview(project_id=project.id, result=result)
    db.add(record)
    await db.commit()
    return {"id": record.id, "scanned": result["scanned"], "flagged": result["flagged"]}


@router.get("")
async def latest_review(project: Scope, db: Db):
    records = list(await db.scalars(reviews(project).limit(2)))
    if not records:
        return None
    current = records[0]
    previous = records[1] if len(records) > 1 else None
    past = {row["path"]: row["score"] for row in previous.result["modules"]} if previous else {}
    return {
        **current.result,
        "created_at": current.created_at,
        "previous_at": previous.created_at if previous else None,
        "modules": [
            {**row, "previous_score": past.get(row["path"])} for row in current.result["modules"]
        ],
    }
