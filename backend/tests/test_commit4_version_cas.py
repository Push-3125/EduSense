"""Tests for Commit 4: explicit version counters, CAS summary writes, generating ownership token,
LLM timeout bounds, and course/chapter staleness flags."""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.courses import router as courses_router
from app.clients.storage_client import StorageError
from app.core.errors import GeminiTimeoutError
from app.core.security import get_current_active_user
from app.models.course_summary import CourseSummary
from app.repositories.chapter_repo import ChapterRepository
from app.repositories.chunk_repo import DocumentChunkRepository
from app.repositories.course_repo import CourseRepository
from app.repositories.course_summary_repo import CourseSummaryRepository, compute_is_overview_stale
from app.repositories.document_repo import DocumentRepository
from app.services.auth_service import UserDTO
from app.services.chapter_service import (
    CHAPTER_GENERATING_STALE_SECONDS,
    CHAPTER_SUMMARY_LLM_TIMEOUT_SECONDS,
    ChapterService,
    ChapterSummaryConflictError,
    GeneratedChapterContent,
    _is_chapter_summary_stale,
    get_chapter_service,
)
from app.services.course_summary_service import (
    COURSE_SUMMARY_LLM_TIMEOUT_SECONDS,
    ChapterItem,
    ConceptItem,
    CourseSummaryConflictError,
    CourseSummaryService,
    GeneratedCourseSummary,
)
from app.services.document_service import DocumentService
from app.services.sanitizer import PromptSanitizer


def _resolve_test_db_url() -> str | None:
    env_url = os.environ.get("TEST_DATABASE_URL")
    if env_url:
        return env_url
    try:
        socket.gethostbyname("postgres")
        return "postgresql+asyncpg://edusense:edusense_dev_password@postgres:5432/edusense_test"
    except OSError:
        return None


def _make_user_dto(user_id: uuid.UUID | None = None) -> UserDTO:
    return UserDTO(
        id=user_id or uuid.uuid4(),
        email="student@edusense.vn",
        full_name="Test Student",
        role="student",
        current_plan_code="free",
        is_active=True,
        is_email_verified=True,
        created_at=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# Unit tests: LLM timeout invariants, conditional abort restore, 504 mapping, edit seq bump
# ---------------------------------------------------------------------------


def test_llm_timeout_budgets_strictly_below_stale_and_redis_lock_ttls() -> None:
    """Timeout including internal retries must finish strictly before Azure TCP idle (240s) and stale recovery."""
    assert 0 < CHAPTER_SUMMARY_LLM_TIMEOUT_SECONDS <= 210.0 < 240.0 < CHAPTER_GENERATING_STALE_SECONDS
    assert 0 < COURSE_SUMMARY_LLM_TIMEOUT_SECONDS < 180


@pytest.mark.asyncio
async def test_summarize_chapter_timeout_passes_ownership_seq_and_router_returns_504(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timed-out summarize_chapter aborts with conditional seq revert, raises GeminiTimeoutError -> 504."""
    import app.services.chapter_service as chapter_svc_mod

    user_id = uuid.uuid4()
    course_id = uuid.uuid4()
    chapter_id = uuid.uuid4()
    now = datetime.now(UTC)

    course = SimpleNamespace(id=course_id, user_id=user_id, name="Course Timeout")
    chapter = SimpleNamespace(
        id=chapter_id,
        course_id=course_id,
        user_id=user_id,
        chapter_index=1,
        title="Chuong 1",
        short_description="",
        detailed_summary="",
        key_topics=[],
        key_concepts=[],
        source_document_id=None,
        start_page=1,
        end_page=2,
        start_chunk_index=None,
        end_chunk_index=None,
        source_mode="lecture_1to1",
        origin_mode="lecture_1to1",
        status="pending",
        generating_started_at=None,
        content_version=2,
        summary_based_on_version=None,
        summary_generation_seq=4,
        created_at=now,
        updated_at=now,
        is_edited=False,
        clo_ids=[],
        summary_scope_mode="chapter_current",
    )

    course_repo = MagicMock()
    course_repo.get_by_id_and_user = AsyncMock(return_value=course)
    chapter_repo = MagicMock()
    chapter_repo.session = SimpleNamespace(commit=AsyncMock(), get_bind=lambda: None)
    chapter_repo.acquire_course_lock = AsyncMock()
    chapter_repo.get_by_course_and_id = AsyncMock(return_value=chapter)
    captured_restore_seqs: list[int | None] = []

    async def _restore_mock(**kwargs: Any) -> bool:
        captured_restore_seqs.append(kwargs.get("expected_generation_seq"))
        return True

    chapter_repo.restore_status_on_abort = AsyncMock(side_effect=_restore_mock)

    async def _update(ch: Any, **updates: Any) -> Any:
        for k, v in updates.items():
            setattr(ch, k, v)
        return ch

    chapter_repo.update = AsyncMock(side_effect=_update)

    chunk_repo = MagicMock()
    chunk_repo.get_text_chunks_with_role_by_chapter = AsyncMock(
        return_value=[(SimpleNamespace(id=uuid.uuid4(), chunk_index=0, page_number=1, content="Chunk text"), "lecture")]
    )

    svc = ChapterService(course_repo=course_repo, chapter_repo=chapter_repo, chunk_repo=chunk_repo)

    async def _slow_llm(**_kwargs: Any) -> tuple[GeneratedChapterContent, str, float, str]:
        await asyncio.sleep(0.5)
        raise AssertionError("Should have timed out before returning")

    monkeypatch.setattr(chapter_svc_mod, "CHAPTER_SUMMARY_LLM_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(svc, "_generate_chapter_summary", _slow_llm)

    with pytest.raises(GeminiTimeoutError):
        await svc.summarize_chapter(user_id=user_id, course_id=course_id, chapter_id=chapter_id)

    assert chapter.summary_generation_seq == 5
    assert captured_restore_seqs == [5]

    # Router maps GeminiTimeoutError on chapter summarize to HTTP 504
    app = FastAPI()
    app.include_router(courses_router)
    app.dependency_overrides[get_current_active_user] = lambda: _make_user_dto(user_id)
    app.dependency_overrides[get_chapter_service] = lambda: svc

    async def _slow_timeout(**_kwargs: Any) -> Any:
        raise GeminiTimeoutError("timed out")

    svc.summarize_chapter = _slow_timeout  # type: ignore[method-assign]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post(f"/api/v1/courses/{course_id}/chapters/{chapter_id}/summarize")
    assert resp.status_code == 504

    # Router maps ChapterSummaryConflictError (CAS rejection) to HTTP 409
    async def _cas_conflict(**_kwargs: Any) -> Any:
        raise ChapterSummaryConflictError("stale cas")

    svc.summarize_chapter = _cas_conflict  # type: ignore[method-assign]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp_409 = await client.post(f"/api/v1/courses/{course_id}/chapters/{chapter_id}/summarize")
    assert resp_409.status_code == 409


@pytest.mark.asyncio
async def test_manual_edits_and_staleness_helpers() -> None:
    """edit_chapter_summary and CourseSummaryRepository.update_summary bump summary_generation_seq,
    and staleness helpers match COALESCE(..., -1) semantics."""
    assert compute_is_overview_stale(based_on_structure_version=None, course_structure_version=0) is True
    assert compute_is_overview_stale(based_on_structure_version=0, course_structure_version=0) is False
    assert compute_is_overview_stale(based_on_structure_version=1, course_structure_version=2) is True

    ch_pending = SimpleNamespace(
        status="pending",
        detailed_summary="",
        content_version=3,
        summary_based_on_version=None,
    )
    assert _is_chapter_summary_stale(ch_pending) is False
    ch_fresh = SimpleNamespace(status="ready", detailed_summary="ok", content_version=2, summary_based_on_version=2)
    assert _is_chapter_summary_stale(ch_fresh) is False
    ch_stale = SimpleNamespace(status="ready", detailed_summary="ok", content_version=3, summary_based_on_version=2)
    assert _is_chapter_summary_stale(ch_stale) is True

    user_id = uuid.uuid4()
    course_id = uuid.uuid4()
    chapter_id = uuid.uuid4()
    now = datetime.now(UTC)

    course = SimpleNamespace(id=course_id, user_id=user_id, name="Test Course")
    chapter = SimpleNamespace(
        id=chapter_id,
        course_id=course_id,
        user_id=user_id,
        chapter_index=1,
        title="Old Title",
        short_description="",
        detailed_summary="Old",
        key_topics=[],
        key_concepts=[],
        source_document_id=None,
        start_page=None,
        end_page=None,
        start_chunk_index=None,
        end_chunk_index=None,
        source_mode="lecture_1to1",
        status="ready",
        generating_started_at=now,
        content_version=4,
        summary_based_on_version=2,
        summary_generation_seq=7,
        created_at=now,
        updated_at=now,
        is_edited=False,
        clo_ids=[],
        summary_scope_mode="chapter_current",
    )

    course_repo = MagicMock()
    course_repo.get_by_id_and_user = AsyncMock(return_value=course)
    chapter_repo = MagicMock()
    chapter_repo.session = None
    chapter_repo.acquire_course_lock = AsyncMock()
    chapter_repo.get_by_course_and_id = AsyncMock(return_value=chapter)

    async def _update(ch: Any, **updates: Any) -> Any:
        for k, v in updates.items():
            setattr(ch, k, v)
        return ch

    chapter_repo.update = AsyncMock(side_effect=_update)

    svc = ChapterService(course_repo=course_repo, chapter_repo=chapter_repo)
    dto = await svc.edit_chapter_summary(
        user_id=user_id,
        course_id=course_id,
        chapter_id=chapter_id,
        detailed_summary="Edited manually",
    )
    assert chapter.summary_generation_seq == 8
    assert chapter.generating_started_at is None
    assert dto.summary_based_on_version == 4
    assert dto.is_summary_stale is False

    # Editing title-only while chapter is stuck in 'generating' clears lock & restores non-generating status
    gen_chapter_empty = SimpleNamespace(
        id=chapter_id,
        course_id=course_id,
        user_id=user_id,
        chapter_index=2,
        title="Stuck Generating Title",
        short_description="",
        detailed_summary="",
        key_topics=[],
        key_concepts=[],
        source_document_id=None,
        start_page=None,
        end_page=None,
        start_chunk_index=None,
        end_chunk_index=None,
        source_mode="lecture_1to1",
        status="generating",
        generating_started_at=now,
        content_version=1,
        summary_based_on_version=None,
        summary_generation_seq=5,
        created_at=now,
        updated_at=now,
        is_edited=False,
        clo_ids=[],
        summary_scope_mode="chapter_current",
    )
    chapter_repo.get_by_course_and_id = AsyncMock(return_value=gen_chapter_empty)
    dto_title_only = await svc.edit_chapter_summary(
        user_id=user_id,
        course_id=course_id,
        chapter_id=chapter_id,
        title="Edited Title Only",
    )
    assert gen_chapter_empty.status == "pending"
    assert gen_chapter_empty.generating_started_at is None
    assert gen_chapter_empty.summary_generation_seq == 6
    assert dto_title_only.status == "pending"

    gen_chapter_ready = SimpleNamespace(
        **{
            **gen_chapter_empty.__dict__,
            "status": "generating",
            "detailed_summary": "Existing",
            "generating_started_at": now,
        }
    )
    chapter_repo.get_by_course_and_id = AsyncMock(return_value=gen_chapter_ready)
    dto_title_ready = await svc.edit_chapter_summary(
        user_id=user_id,
        course_id=course_id,
        chapter_id=chapter_id,
        title="Edited Title With Existing Summary",
    )
    assert gen_chapter_ready.status == "ready"
    assert gen_chapter_ready.generating_started_at is None
    assert dto_title_ready.status == "ready"

    # CourseSummaryRepository.update_summary also increments summary_generation_seq
    fake_session = MagicMock()
    fake_session.flush = AsyncMock()
    sum_repo = CourseSummaryRepository(fake_session)
    orm_summary = CourseSummary(
        id=uuid.uuid4(),
        course_id=course_id,
        user_id=user_id,
        overview="Old",
        chapters=[],
        key_concepts=[],
        source_document_ids=[],
        status="completed",
        summary_generation_seq=3,
    )
    await sum_repo.update_summary(orm_summary, overview="Edited Overview", is_edited=True)
    assert orm_summary.summary_generation_seq == 4


# ---------------------------------------------------------------------------
# Real PostgreSQL 16 tests: ownership token, CAS, version counters, & staleness
# ---------------------------------------------------------------------------


@pytest.mark.postgres
@pytest.mark.asyncio
async def test_postgres_chapter_cas_ownership_token_and_stale_takeover_isolation() -> None:
    """Verify slow request A (stale generating) neither clears B's generating lock nor overwrites B's summary,
    while user re-summarize (== content_version) succeeds and older version (<) is rejected."""
    db_url = _resolve_test_db_url()
    if not db_url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("REQUIRE_POSTGRES_TESTS=1 but PostgreSQL test database URL is unavailable")
        pytest.skip("PostgreSQL test database unavailable")

    engine = create_async_engine(db_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    course_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    ch_id = uuid.uuid4()

    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, is_active, is_email_verified, current_plan_code) "
                    "VALUES (:uid, :email, 'hash', true, true, 'free')"
                ),
                {"uid": user_id, "email": f"cas_{user_id.hex[:8]}@edusense.test"},
            )
            await conn.execute(
                text("INSERT INTO courses (id, user_id, name, status) VALUES (:cid, :uid, 'CAS Course', 'active')"),
                {"cid": course_id, "uid": user_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO documents (id, user_id, course_id, title, original_file_name, "
                    "storage_object_key, file_type, file_size_bytes, status, total_chunks, chunks_processed, "
                    "document_role) VALUES (:did, :uid, :cid, 'Doc 1', 'doc1.pdf', :k, 'application/pdf', 32, "
                    "'embedded', 1, 1, 'lecture')"
                ),
                {"did": doc_id, "uid": user_id, "cid": course_id, "k": f"docs/{doc_id}.pdf"},
            )
            # Simulate request A already having started > 300s ago with summary_generation_seq=1
            stale_ts = datetime.now(UTC) - timedelta(seconds=CHAPTER_GENERATING_STALE_SECONDS + 30)
            await conn.execute(
                text(
                    "INSERT INTO course_chapters (id, course_id, user_id, source_document_id, chapter_index, "
                    "title, status, generating_started_at, content_version, summary_generation_seq) "
                    "VALUES (:chid, :cid, :uid, :did, 1, 'Chuong 1', 'generating', :ts, 0, 1)"
                ),
                {"chid": ch_id, "cid": course_id, "uid": user_id, "did": doc_id, "ts": stale_ts},
            )
            await conn.execute(
                text(
                    "INSERT INTO document_chunks (id, document_id, chapter_id, chunk_index, content, page_number) "
                    "VALUES (:ckid, :did, :chid, 0, 'Chunk alpha content', 1)"
                ),
                {"ckid": uuid.uuid4(), "did": doc_id, "chid": ch_id},
            )

        # 1. Request B claims stale generating chapter (seq becomes 2)
        async with session_factory() as s_b:
            ch_repo_b = ChapterRepository(s_b)
            await ch_repo_b.acquire_course_lock(course_id, lock_timeout_ms=3000)
            ch_b = await ch_repo_b.get_by_course_and_id(course_id=course_id, chapter_id=ch_id, user_id=user_id)
            assert ch_b is not None
            assert ch_b.summary_generation_seq == 1
            await ch_repo_b.update(
                ch_b,
                status="generating",
                generating_started_at=datetime.now(UTC),
                summary_generation_seq=2,
            )
            await s_b.commit()

        # 2. Request A (holding old token seq=1) aborts -> conditional restore MUST NOT revert B's generating status!
        async with session_factory() as s_a_abort:
            ch_repo_a = ChapterRepository(s_a_abort)
            reverted = await ch_repo_a.restore_status_on_abort(
                course_id=course_id,
                chapter_id=ch_id,
                user_id=user_id,
                previous_status="pending",
                expected_generation_seq=1,
            )
            assert reverted is False

        async with engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT status, summary_generation_seq FROM course_chapters WHERE id = :chid"),
                    {"chid": ch_id},
                )
            ).one()
            assert row[0] == "generating"
            assert row[1] == 2

        # 3. Request A (seq=1) tries to persist summary -> CAS MUST reject (return None)
        async with session_factory() as s_a_write:
            ch_repo_aw = ChapterRepository(s_a_write)
            await ch_repo_aw.acquire_course_lock(course_id, lock_timeout_ms=3000)
            res_a = await ch_repo_aw.update_summary_cas(
                course_id=course_id,
                chapter_id=ch_id,
                user_id=user_id,
                expected_generation_seq=1,
                start_content_version=0,
                title="Chuong 1",
                short_description="Stale A",
                detailed_summary="Summary from slow A",
                key_topics=[],
                key_concepts=[],
                status="ready",
                clo_ids=[],
            )
            assert res_a is None
            await s_a_write.commit()

        # 4. Request B (seq=2) finishes -> CAS succeeds and persists B's summary
        async with session_factory() as s_b_write:
            ch_repo_bw = ChapterRepository(s_b_write)
            await ch_repo_bw.acquire_course_lock(course_id, lock_timeout_ms=3000)
            res_b = await ch_repo_bw.update_summary_cas(
                course_id=course_id,
                chapter_id=ch_id,
                user_id=user_id,
                expected_generation_seq=2,
                start_content_version=0,
                title="Chuong 1",
                short_description="Fresh B",
                detailed_summary="Summary from B",
                key_topics=["B1"],
                key_concepts=[],
                status="ready",
                clo_ids=[],
            )
            assert res_b is not None
            assert res_b.detailed_summary == "Summary from B"
            assert res_b.summary_based_on_version == 0
            assert res_b.generating_started_at is None
            await s_b_write.commit()

        # 5. End-to-end ChapterService.summarize_chapter: stale slow A vs takeover B, plus == re-summarize
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE course_chapters SET status = 'pending', generating_started_at = :ts "
                    "WHERE id = :chid"
                ),
                {"chid": ch_id, "ts": stale_ts},
            )

        a_in_llm = asyncio.Event()
        release_a = asyncio.Event()

        async def _run_svc_call(label: str, *, wait_events: bool) -> Any:
            async with session_factory() as sess:
                svc = ChapterService(
                    course_repo=CourseRepository(sess),
                    chapter_repo=ChapterRepository(sess),
                    chunk_repo=DocumentChunkRepository(sess),
                    summary_repo=CourseSummaryRepository(sess),
                )

                async def _fake_gen(**_kwargs: Any) -> tuple[GeneratedChapterContent, str, float, str]:
                    if wait_events:
                        a_in_llm.set()
                        await release_a.wait()
                    return (
                        GeneratedChapterContent(
                            title="Chuong 1",
                            short_description=f"Desc {label}",
                            detailed_summary=f"Summary {label}",
                            key_topics=[],
                            key_concepts=[],
                        ),
                        "ready",
                        0.95,
                        "high",
                    )

                svc._generate_chapter_summary = _fake_gen  # type: ignore[method-assign]
                res_dto = await svc.summarize_chapter(
                    user_id=user_id,
                    course_id=course_id,
                    chapter_id=ch_id,
                )
                await sess.commit()
                return res_dto

        task_a = asyncio.create_task(_run_svc_call("slow_A", wait_events=True))
        await a_in_llm.wait()
        # Backdate A's generating_started_at so B legitimately takes over as stale recovery
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE course_chapters SET generating_started_at = :ts WHERE id = :chid"),
                {"chid": ch_id, "ts": stale_ts},
            )
        dto_b = await _run_svc_call("takeover_B", wait_events=False)
        assert dto_b.detailed_summary == "Summary takeover_B"
        assert dto_b.is_summary_stale is False

        release_a.set()
        with pytest.raises(ChapterSummaryConflictError):
            await task_a

        async with session_factory() as s_verify_b:
            row_b = await ChapterRepository(s_verify_b).get_by_course_and_id(
                course_id=course_id, chapter_id=ch_id, user_id=user_id
            )
            assert row_b is not None
            assert row_b.detailed_summary == "Summary takeover_B"

        # 6. User re-summarizes at unchanged content_version (==): must succeed!
        dto_rerun = await _run_svc_call("rerun_same_version", wait_events=False)
        assert dto_rerun.detailed_summary == "Summary rerun_same_version"

        # 7. Bump content_version to 2 and persist v=2, then assert older v=1 CAS fails (<)
        async with session_factory() as s_ver:
            ch_repo_v = ChapterRepository(s_ver)
            await ch_repo_v.acquire_course_lock(course_id, lock_timeout_ms=3000)
            await ch_repo_v.increment_content_version([ch_id], course_id=course_id)
            await ch_repo_v.increment_content_version([ch_id], course_id=course_id)
            cur = await ch_repo_v.get_by_course_and_id(course_id=course_id, chapter_id=ch_id, user_id=user_id)
            assert cur is not None
            assert cur.content_version == 2
            next_seq = int(cur.summary_generation_seq) + 1
            await ch_repo_v.update(cur, summary_generation_seq=next_seq)
            saved_v2 = await ch_repo_v.update_summary_cas(
                course_id=course_id,
                chapter_id=ch_id,
                user_id=user_id,
                expected_generation_seq=next_seq,
                start_content_version=2,
                title="Chuong 1",
                short_description="At v2",
                detailed_summary="Authoritative v2",
                key_topics=[],
                key_concepts=[],
                status="ready",
                clo_ids=[],
            )
            assert saved_v2 is not None
            next_seq2 = int(saved_v2.summary_generation_seq) + 1
            await ch_repo_v.update(saved_v2, summary_generation_seq=next_seq2)
            rejected_older = await ch_repo_v.update_summary_cas(
                course_id=course_id,
                chapter_id=ch_id,
                user_id=user_id,
                expected_generation_seq=next_seq2,
                start_content_version=1,
                title="Chuong 1",
                short_description="Older v1",
                detailed_summary="Should be rejected",
                key_topics=[],
                key_concepts=[],
                status="ready",
                clo_ids=[],
            )
            assert rejected_older is None
            await s_ver.commit()
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
        await engine.dispose()


@pytest.mark.postgres
@pytest.mark.asyncio
async def test_postgres_explicit_version_increments_and_course_summary_cas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify explicit chapter_structure_version / content_version updates (no blind trigger on metadata edit),
    plus CourseSummary CAS (<= version, seq ownership) and is_overview_stale."""
    db_url = _resolve_test_db_url()
    if not db_url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("REQUIRE_POSTGRES_TESTS=1 but PostgreSQL test database URL is unavailable")
        pytest.skip("PostgreSQL test database unavailable")

    engine = create_async_engine(db_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    course_id = uuid.uuid4()
    doc1_id = uuid.uuid4()
    doc2_id = uuid.uuid4()

    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, is_active, is_email_verified, current_plan_code) "
                    "VALUES (:uid, :email, 'hash', true, true, 'free')"
                ),
                {"uid": user_id, "email": f"cs_cas_{user_id.hex[:8]}@edusense.test"},
            )
            await conn.execute(
                text(
                    "INSERT INTO courses (id, user_id, name, status) "
                    "VALUES (:cid, :uid, 'Versioned Course', 'active')"
                ),
                {"cid": course_id, "uid": user_id},
            )
            for did, title in [(doc1_id, "Lecture 1"), (doc2_id, "Lecture 2")]:
                await conn.execute(
                    text(
                        "INSERT INTO documents (id, user_id, course_id, title, original_file_name, "
                        "storage_object_key, file_type, file_size_bytes, status, total_chunks, chunks_processed, "
                        "document_role) VALUES (:did, :uid, :cid, :t, 'f.pdf', :k, 'application/pdf', 64, "
                        "'embedded', 1, 1, 'lecture')"
                    ),
                    {"did": did, "uid": user_id, "cid": course_id, "t": title, "k": f"docs/{did}.pdf"},
                )
                await conn.execute(
                    text(
                        "INSERT INTO document_chunks (id, document_id, chunk_index, content, page_number) "
                        "VALUES (:ckid, :did, 0, :txt, 1)"
                    ),
                    {"ckid": uuid.uuid4(), "did": did, "txt": f"Noi dung chinh cua {title}"},
                )

        # 1. Ingest doc1 -> structure v=1, chapter 1 content_version=1
        async with session_factory() as s1:
            doc1 = await DocumentRepository(s1).get_by_id_and_user(document_id=doc1_id, user_id=user_id)
            assert doc1 is not None
            ch_svc = ChapterService(
                course_repo=CourseRepository(s1),
                chapter_repo=ChapterRepository(s1),
                chunk_repo=DocumentChunkRepository(s1),
                summary_repo=CourseSummaryRepository(s1),
            )
            ch_list = await ch_svc.process_document_post_ingestion(doc1)
            assert len(ch_list) == 1
            ch1_id = ch_list[0].id
            await s1.commit()

        async with session_factory() as s_chk1:
            c1 = await CourseRepository(s_chk1).get_by_id(course_id=course_id, user_id=user_id)
            ch1 = await ChapterRepository(s_chk1).get_by_course_and_id(
                course_id=course_id, chapter_id=ch1_id, user_id=user_id
            )
            assert c1 is not None and ch1 is not None
            assert c1.chapter_structure_version == 1
            assert ch1.content_version == 1

            # Structural chapter update (title) bumps chapter_structure_version, NOT content_version;
            # Non-structural update (status) bumps NEITHER counter (Spec §6.4 + centralized repo bumps).
            await ChapterRepository(s_chk1).acquire_course_lock(course_id, lock_timeout_ms=3000)
            ch1_locked = await ChapterRepository(s_chk1).get_by_course_and_id(
                course_id=course_id, chapter_id=ch1_id, user_id=user_id
            )
            assert ch1_locked is not None
            await ChapterRepository(s_chk1).update(ch1_locked, title="Renamed Title")
            await ChapterRepository(s_chk1).update(ch1_locked, status="pending")
            await s_chk1.commit()
            c_after_rename = await CourseRepository(s_chk1).get_by_id(course_id=course_id, user_id=user_id)
            ch1_after_meta = await ChapterRepository(s_chk1).get_by_course_and_id(
                course_id=course_id, chapter_id=ch1_id, user_id=user_id
            )
            assert c_after_rename is not None and ch1_after_meta is not None
            assert c_after_rename.chapter_structure_version == 2
            assert ch1_after_meta.content_version == 1

        # 2. Generate Course Summary at v=2 -> is_overview_stale == False
        fake_llm = MagicMock()
        fake_llm.model = "deepseek-flash"

        async def _fake_course_structured(**_kwargs: Any) -> GeneratedCourseSummary:
            return GeneratedCourseSummary(
                overview="Tong quan mon hoc v1",
                chapters=[
                    ChapterItem(chapter_index=1, title="Renamed Title", description="Desc", key_topics=["T1"])
                ],
                key_concepts=[ConceptItem(concept="C1", definition="D1", chapter_index=1)],
            )

        fake_llm.agenerate_structured = AsyncMock(side_effect=_fake_course_structured)
        fake_usage = MagicMock()
        fake_usage.log_ai_call = AsyncMock()
        fake_quota = MagicMock()
        fake_quota.reserve = MagicMock(
            return_value=MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock(return_value=False))
        )

        async with session_factory() as s_sum1:
            cs_svc1 = CourseSummaryService(
                course_repo=CourseRepository(s_sum1),
                document_repo=DocumentRepository(s_sum1),
                chunk_repo=DocumentChunkRepository(s_sum1),
                summary_repo=CourseSummaryRepository(s_sum1),
                gemini_adapter=fake_llm,
                usage_logger=fake_usage,
                quota_service=fake_quota,
                sanitizer=PromptSanitizer(),
                chapter_repo=ChapterRepository(s_sum1),
                redis_client=None,
            )
            dto_v1 = await cs_svc1.generate_or_update_summary(
                user_id=user_id, course_id=course_id, force_refresh=True
            )
            assert dto_v1.based_on_structure_version == 2
            assert dto_v1.is_overview_stale is False
            assert dto_v1.summary_generation_seq == 1

        # 3. Ingest doc2 -> bumps chapter_structure_version to 3 -> GET summary shows is_overview_stale=True
        async with session_factory() as s2:
            doc2 = await DocumentRepository(s2).get_by_id_and_user(document_id=doc2_id, user_id=user_id)
            assert doc2 is not None
            await ChapterService(
                course_repo=CourseRepository(s2),
                chapter_repo=ChapterRepository(s2),
                chunk_repo=DocumentChunkRepository(s2),
                summary_repo=CourseSummaryRepository(s2),
            ).process_document_post_ingestion(doc2)
            await s2.commit()

        async with session_factory() as s_get_stale:
            cs_svc_get = CourseSummaryService(
                course_repo=CourseRepository(s_get_stale),
                document_repo=DocumentRepository(s_get_stale),
                chunk_repo=DocumentChunkRepository(s_get_stale),
                summary_repo=CourseSummaryRepository(s_get_stale),
                gemini_adapter=fake_llm,
                usage_logger=fake_usage,
                quota_service=fake_quota,
                sanitizer=PromptSanitizer(),
                chapter_repo=ChapterRepository(s_get_stale),
                redis_client=None,
            )
            got_dto, _meta = await cs_svc_get.get_summary_with_syllabus_status(
                user_id=user_id, course_id=course_id
            )
            assert got_dto is not None
            assert got_dto.based_on_structure_version == 2
            assert got_dto.is_overview_stale is True

        # 4. Stale CourseSummary job at v=2, seq=1 rejected when v=3 finishes first; then == rerun at v=3 succeeds
        async with session_factory() as s_sum2:
            sum_repo2 = CourseSummaryRepository(s_sum2)
            new_seq = await sum_repo2.claim_generation_seq(course_id=course_id, user_id=user_id)
            assert new_seq == 2
            stale_write = await sum_repo2.upsert_summary_cas(
                course_id=course_id,
                user_id=user_id,
                overview="Old seq 1",
                chapters=[],
                key_concepts=[],
                source_document_ids=[doc1_id],
                model_name="deepseek-flash",
                start_structure_version=2,
                expected_generation_seq=1,
            )
            assert stale_write is None

            fresh_v3 = await sum_repo2.upsert_summary_cas(
                course_id=course_id,
                user_id=user_id,
                overview="Fresh v3",
                chapters=[],
                key_concepts=[],
                source_document_ids=[doc1_id, doc2_id],
                model_name="deepseek-flash",
                start_structure_version=3,
                expected_generation_seq=2,
            )
            assert fresh_v3 is not None
            assert fresh_v3.based_on_structure_version == 3
            await s_sum2.commit()

        # Re-summarize at same v=3 (==) succeeds via service
        async with session_factory() as s_sum_eq:
            cs_svc_eq = CourseSummaryService(
                course_repo=CourseRepository(s_sum_eq),
                document_repo=DocumentRepository(s_sum_eq),
                chunk_repo=DocumentChunkRepository(s_sum_eq),
                summary_repo=CourseSummaryRepository(s_sum_eq),
                gemini_adapter=fake_llm,
                usage_logger=fake_usage,
                quota_service=fake_quota,
                sanitizer=PromptSanitizer(),
                chapter_repo=ChapterRepository(s_sum_eq),
                redis_client=None,
            )
            dto_eq = await cs_svc_eq.generate_or_update_summary(
                user_id=user_id, course_id=course_id, force_refresh=True
            )
            assert dto_eq.based_on_structure_version == 3
            assert dto_eq.summary_generation_seq == 3
            assert dto_eq.is_overview_stale is False

            # CourseSummaryConflictError raised if CAS write returns None
            mock_sum_repo = MagicMock()
            mock_sum_repo.claim_generation_seq = AsyncMock(return_value=99)
            mock_sum_repo.upsert_summary_cas = AsyncMock(return_value=None)
            mock_sum_repo.get_by_course_id = AsyncMock(return_value=fresh_v3)
            cs_svc_conflict = CourseSummaryService(
                course_repo=CourseRepository(s_sum_eq),
                document_repo=DocumentRepository(s_sum_eq),
                chunk_repo=DocumentChunkRepository(s_sum_eq),
                summary_repo=mock_sum_repo,
                gemini_adapter=fake_llm,
                usage_logger=fake_usage,
                quota_service=fake_quota,
                sanitizer=PromptSanitizer(),
                chapter_repo=ChapterRepository(s_sum_eq),
                redis_client=None,
            )
            with pytest.raises(CourseSummaryConflictError):
                await cs_svc_conflict.generate_or_update_summary(
                    user_id=user_id, course_id=course_id, force_refresh=True
                )

        # 5. delete_document bumps chapter_structure_version and affected chapter content_version
        mock_storage = MagicMock()
        mock_storage.delete_file = MagicMock(side_effect=StorageError("ignore cleanup in test"))
        async with session_factory() as s_del:
            del_svc = DocumentService(
                document_repo=DocumentRepository(s_del),
                course_repo=CourseRepository(s_del),
                storage_client=mock_storage,
                chunk_repo=DocumentChunkRepository(s_del),
                chapter_repo=ChapterRepository(s_del),
            )
            await del_svc.delete_document(document_id=doc1_id, user_id=user_id)

        async with session_factory() as s_chk2:
            c_after_del = await CourseRepository(s_chk2).get_by_id(course_id=course_id, user_id=user_id)
            ch1_after_del = await ChapterRepository(s_chk2).get_by_course_and_id(
                course_id=course_id, chapter_id=ch1_id, user_id=user_id
            )
            assert c_after_del is not None and ch1_after_del is not None
            assert c_after_del.chapter_structure_version == 4
            assert ch1_after_del.content_version == 2
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
        await engine.dispose()
