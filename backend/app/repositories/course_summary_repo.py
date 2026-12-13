"""Course summary repository and SQLAlchemy model for course-level synthesis (NotebookLM style)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.course_summary import CourseSummary


def compute_is_overview_stale(
    *,
    based_on_structure_version: int | None,
    course_structure_version: int | None,
) -> bool:
    """Compute whether a course overview summary is behind courses.chapter_structure_version."""
    if course_structure_version is None:
        return False
    effective_based = -1 if based_on_structure_version is None else int(based_on_structure_version)
    return int(course_structure_version) > effective_based


@dataclass
class CourseSummaryDTO:
    """Decoupled domain DTO for course summaries."""

    id: uuid.UUID
    course_id: uuid.UUID
    user_id: uuid.UUID
    overview: str
    chapters: list[dict[str, Any]]
    key_concepts: list[dict[str, Any]]
    status: str
    model_name: str | None
    source_document_ids: list[str]
    created_at: datetime
    updated_at: datetime
    is_edited: bool = False
    clo_ids: list[str] = field(default_factory=list)
    summary_scope_mode: str = "document_outline"
    based_on_structure_version: int | None = None
    summary_generation_seq: int = 0
    is_overview_stale: bool = False

    @classmethod
    def from_orm(
        cls,
        summary: CourseSummary,
        *,
        course_structure_version: int | None = None,
    ) -> CourseSummaryDTO:
        based_on = getattr(summary, "based_on_structure_version", None)
        return cls(
            id=summary.id,
            course_id=summary.course_id,
            user_id=summary.user_id,
            overview=summary.overview,
            chapters=summary.chapters or [],
            key_concepts=summary.key_concepts or [],
            status=summary.status,
            model_name=summary.model_name,
            source_document_ids=[str(doc_id) for doc_id in (summary.source_document_ids or [])],
            created_at=summary.created_at,
            updated_at=summary.updated_at,
            is_edited=bool(getattr(summary, "is_edited", False)),
            clo_ids=[str(c) for c in (getattr(summary, "clo_ids", None) or [])],
            summary_scope_mode=getattr(summary, "summary_scope_mode", None) or "document_outline",
            based_on_structure_version=based_on,
            summary_generation_seq=int(getattr(summary, "summary_generation_seq", 0) or 0),
            is_overview_stale=compute_is_overview_stale(
                based_on_structure_version=based_on,
                course_structure_version=course_structure_version,
            ),
        )


class CourseSummaryRepository:
    """Repository handling persistence operations for course summaries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_course_id(
        self, course_id: uuid.UUID, user_id: uuid.UUID
    ) -> CourseSummary | None:
        """Get course summary enforcing tenant isolation."""
        stmt = select(CourseSummary).where(
            CourseSummary.course_id == course_id,
            CourseSummary.user_id == user_id,
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def upsert_summary(
        self,
        course_id: uuid.UUID,
        user_id: uuid.UUID,
        overview: str,
        chapters: list[dict[str, Any]],
        key_concepts: list[dict[str, Any]],
        source_document_ids: list[uuid.UUID],
        model_name: str | None = None,
        status: str = "completed",
        is_edited: bool = False,
        clo_ids: list[str] | None = None,
        summary_scope_mode: str = "document_outline",
    ) -> CourseSummary:
        """Create or update course summary record."""
        existing = await self.get_by_course_id(course_id=course_id, user_id=user_id)
        if existing:
            existing.overview = overview
            existing.chapters = chapters
            existing.key_concepts = key_concepts
            existing.source_document_ids = [str(d) for d in source_document_ids]
            existing.model_name = model_name
            existing.status = status
            existing.is_edited = is_edited
            if clo_ids is not None:
                existing.clo_ids = clo_ids
            existing.summary_scope_mode = summary_scope_mode
            existing.updated_at = datetime.now(UTC)
            await self.session.flush()
            return existing

        bind = self.session.get_bind() if hasattr(self.session, "get_bind") else None
        if bind is not None and getattr(bind.dialect, "name", None) == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            stmt = (
                pg_insert(CourseSummary)
                .values(
                    course_id=course_id,
                    user_id=user_id,
                    overview=overview,
                    chapters=chapters,
                    key_concepts=key_concepts,
                    source_document_ids=[str(d) for d in source_document_ids],
                    model_name=model_name,
                    status=status,
                    is_edited=is_edited,
                    clo_ids=clo_ids if clo_ids is not None else [],
                    summary_scope_mode=summary_scope_mode,
                )
                .on_conflict_do_update(
                    constraint="uq_course_summaries_course",
                    set_={
                        "user_id": user_id,
                        "overview": overview,
                        "chapters": chapters,
                        "key_concepts": key_concepts,
                        "source_document_ids": [str(d) for d in source_document_ids],
                        "model_name": model_name,
                        "status": status,
                        "is_edited": is_edited,
                        "clo_ids": clo_ids if clo_ids is not None else [],
                        "summary_scope_mode": summary_scope_mode,
                        "updated_at": datetime.now(UTC),
                    },
                )
                .returning(CourseSummary)
            )
            result = await self.session.execute(stmt)
            return result.scalar_one()

        summary = CourseSummary(
            course_id=course_id,
            user_id=user_id,
            overview=overview,
            chapters=chapters,
            key_concepts=key_concepts,
            source_document_ids=[str(d) for d in source_document_ids],
            model_name=model_name,
            status=status,
            is_edited=is_edited,
            clo_ids=clo_ids if clo_ids is not None else [],
            summary_scope_mode=summary_scope_mode,
        )
        self.session.add(summary)
        await self.session.flush()
        return summary

    async def update_summary(
        self,
        summary: CourseSummary,
        *,
        overview: str | None = None,
        chapters: list[dict[str, Any]] | None = None,
        key_concepts: list[dict[str, Any]] | None = None,
        is_edited: bool | None = None,
        clo_ids: list[str] | None = None,
        summary_scope_mode: str | None = None,
    ) -> CourseSummary:
        """Partially update an existing course summary inline (YC 1), invalidating in-flight AI seq."""
        if overview is not None:
            summary.overview = overview
        if chapters is not None:
            summary.chapters = chapters
        if key_concepts is not None:
            summary.key_concepts = key_concepts
        if is_edited is not None:
            summary.is_edited = is_edited
        if clo_ids is not None:
            summary.clo_ids = clo_ids
        if summary_scope_mode is not None:
            summary.summary_scope_mode = summary_scope_mode
        summary.summary_generation_seq = int(getattr(summary, "summary_generation_seq", 0) or 0) + 1
        summary.updated_at = datetime.now(UTC)
        await self.session.flush()
        return summary

    async def claim_generation_seq(
        self,
        course_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> int | None:
        """Atomically allocate a new monotonic summary_generation_seq on an existing summary row."""
        stmt = (
            update(CourseSummary)
            .where(
                CourseSummary.course_id == course_id,
                CourseSummary.user_id == user_id,
            )
            .values(
                summary_generation_seq=CourseSummary.summary_generation_seq + 1,
                updated_at=datetime.now(UTC),
            )
            .returning(CourseSummary.summary_generation_seq)
        )
        res = await self.session.execute(stmt)
        await self.session.flush()
        seq = res.scalar_one_or_none()
        return int(seq) if seq is not None else None

    async def upsert_summary_cas(
        self,
        *,
        course_id: uuid.UUID,
        user_id: uuid.UUID,
        overview: str,
        chapters: list[dict[str, Any]],
        key_concepts: list[dict[str, Any]],
        source_document_ids: list[uuid.UUID],
        model_name: str | None,
        start_structure_version: int,
        expected_generation_seq: int | None,
        status: str = "completed",
        is_edited: bool = False,
        clo_ids: list[str] | None = None,
        summary_scope_mode: str = "document_outline",
    ) -> CourseSummary | None:
        """Conditionally persist course summary via CAS (<= version and monotonic generation seq)."""
        doc_ids_str = [str(d) for d in source_document_ids]
        resolved_clos = clo_ids if clo_ids is not None else []
        now_utc = datetime.now(UTC)

        if expected_generation_seq is not None:
            stmt = (
                update(CourseSummary)
                .where(
                    CourseSummary.course_id == course_id,
                    CourseSummary.user_id == user_id,
                    CourseSummary.summary_generation_seq == expected_generation_seq,
                    func.coalesce(CourseSummary.based_on_structure_version, -1) <= start_structure_version,
                )
                .values(
                    overview=overview,
                    chapters=chapters,
                    key_concepts=key_concepts,
                    source_document_ids=doc_ids_str,
                    model_name=model_name,
                    status=status,
                    is_edited=is_edited,
                    clo_ids=resolved_clos,
                    summary_scope_mode=summary_scope_mode,
                    based_on_structure_version=start_structure_version,
                    updated_at=now_utc,
                )
                .returning(CourseSummary)
            )
            res = await self.session.execute(stmt, execution_options={"populate_existing": True})
            await self.session.flush()
            return res.scalar_one_or_none()

        from sqlalchemy.dialects.postgresql import insert as pg_insert

        ins = pg_insert(CourseSummary).values(
            course_id=course_id,
            user_id=user_id,
            overview=overview,
            chapters=chapters,
            key_concepts=key_concepts,
            source_document_ids=doc_ids_str,
            model_name=model_name,
            status=status,
            is_edited=is_edited,
            clo_ids=resolved_clos,
            summary_scope_mode=summary_scope_mode,
            based_on_structure_version=start_structure_version,
            summary_generation_seq=1,
        )
        upsert_stmt = (
            ins.on_conflict_do_update(
                constraint="uq_course_summaries_course",
                set_={
                    "user_id": user_id,
                    "overview": overview,
                    "chapters": chapters,
                    "key_concepts": key_concepts,
                    "source_document_ids": doc_ids_str,
                    "model_name": model_name,
                    "status": status,
                    "is_edited": is_edited,
                    "clo_ids": resolved_clos,
                    "summary_scope_mode": summary_scope_mode,
                    "based_on_structure_version": start_structure_version,
                    "summary_generation_seq": CourseSummary.summary_generation_seq + 1,
                    "updated_at": now_utc,
                },
                where=func.coalesce(CourseSummary.based_on_structure_version, -1) < start_structure_version,
            )
            .returning(CourseSummary)
        )
        res = await self.session.execute(upsert_stmt, execution_options={"populate_existing": True})
        await self.session.flush()
        return res.scalar_one_or_none()


def get_course_summary_repo(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> CourseSummaryRepository:
    """FastAPI dependency provider for CourseSummaryRepository."""
    return CourseSummaryRepository(session)


__all__ = [
    "CourseSummary",
    "CourseSummaryDTO",
    "CourseSummaryRepository",
    "compute_is_overview_stale",
    "get_course_summary_repo",
]
