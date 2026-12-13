"""Tests for Commit 3: multi-doc 70/30 chunk packing, chapter_id read path, worker retry backoff,
deterministic chunk ordering, and batched backfill_chapter_links script."""

from __future__ import annotations

import os
import socket
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.errors import ChapterLockTimeoutError
from app.repositories.chunk_repo import DocumentChunkRepository
from app.services.chapter_service import (
    ChapterConceptItem,
    ChapterEmptySourceError,
    ChapterService,
    GeneratedChapterContent,
    pack_chapter_chunks_by_source_budget,
)
from app.services.token_budget_service import count_tokens
from scripts.backfill_chapter_links import run_backfill


def _resolve_test_db_url() -> str | None:
    env_url = os.environ.get("TEST_DATABASE_URL")
    if env_url:
        return env_url
    try:
        socket.gethostbyname("postgres")
        return "postgresql+asyncpg://edusense:edusense_dev_password@postgres:5432/edusense_test"
    except OSError:
        return None


def _make_token_block(label: str, repeat: int) -> str:
    return f"{label} " + " ".join(f"{label}_{i}" for i in range(repeat))


# ---------------------------------------------------------------------------
# Unit tests: pack_chapter_chunks_by_source_budget (70/30 + 15% other + spillover)
# ---------------------------------------------------------------------------


def test_pack_chapter_chunks_by_source_budget_ratios_and_spillover() -> None:
    """Verify single-source 100%, 70/30 tb+lecture, 55/30/15 with other, and bidirectional spillover."""
    # 1. Single source (lecture only or other only) gets up to 100%
    only_lec = [(_make_token_block("lec", 20), "lecture") for _ in range(12)]
    packed_only_lec = pack_chapter_chunks_by_source_budget(only_lec, max_tokens=500)
    assert len(packed_only_lec) >= 5
    assert 380 <= sum(count_tokens(t) for t in packed_only_lec) <= 500

    only_other = [(_make_token_block("other", 20), "other") for _ in range(12)]
    packed_only_other = pack_chapter_chunks_by_source_budget(only_other, max_tokens=500)
    assert len(packed_only_other) >= 5
    assert 380 <= sum(count_tokens(t) for t in packed_only_other) <= 500

    # 2. Textbook + Lecture balanced 70/30 when both have surplus
    tb_heavy = [(_make_token_block(f"tb{i}", 4), "textbook") for i in range(60)]
    lec_heavy = [(_make_token_block(f"lec{i}", 4), "lecture") for i in range(60)]
    packed_70_30 = pack_chapter_chunks_by_source_budget(tb_heavy + lec_heavy, max_tokens=1000)
    tb_tokens = sum(count_tokens(t) for t in packed_70_30 if t.startswith("tb"))
    lec_tokens = sum(count_tokens(t) for t in packed_70_30 if t.startswith("lec"))
    assert 660 <= tb_tokens <= 735
    assert 265 <= lec_tokens <= 340
    assert tb_tokens + lec_tokens <= 1000

    # 3. Bidirectional spillover: tiny textbook spills unused quota to large lecture, and vice versa
    tb_tiny = [(_make_token_block("tb0", 4), "textbook")]
    packed_spill_to_lec = pack_chapter_chunks_by_source_budget(tb_tiny + lec_heavy, max_tokens=1000)
    spill_lec_tokens = sum(count_tokens(t) for t in packed_spill_to_lec if t.startswith("lec"))
    assert spill_lec_tokens > 850

    lec_tiny = [(_make_token_block("lec0", 4), "lecture")]
    packed_spill_to_tb = pack_chapter_chunks_by_source_budget(tb_heavy + lec_tiny, max_tokens=1000)
    spill_tb_tokens = sum(count_tokens(t) for t in packed_spill_to_tb if t.startswith("tb"))
    assert spill_tb_tokens > 850

    # 4. Three sources: textbook 55%, lecture 30%, other 15%
    other_heavy = [(_make_token_block(f"oth{i}", 4), "other") for i in range(30)]
    packed_3way = pack_chapter_chunks_by_source_budget(
        tb_heavy + lec_heavy + other_heavy,
        max_tokens=1000,
    )
    oth_tokens = sum(count_tokens(t) for t in packed_3way if t.startswith("oth"))
    tb3_tokens = sum(count_tokens(t) for t in packed_3way if t.startswith("tb"))
    lec3_tokens = sum(count_tokens(t) for t in packed_3way if t.startswith("lec"))
    assert 120 <= oth_tokens <= 180
    assert 520 <= tb3_tokens <= 590
    assert 270 <= lec3_tokens <= 330


# ---------------------------------------------------------------------------
# Unit tests: summarize_chapter() chapter_id read path, fallback, empty guard, sync
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_summarize_chapter_primary_multidoc_fallback_empty_and_sync(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """summarize_chapter reads by chapter_id first (multi-doc), falls back to legacy range,
    rejects empty sources with ChapterEmptySourceError, and syncs course summaries unconditionally."""
    user_id = uuid.uuid4()
    course_id = uuid.uuid4()
    chapter_id = uuid.uuid4()
    now = datetime.now(UTC)

    course = SimpleNamespace(id=course_id, user_id=user_id, name="Test Course", has_syllabus=False)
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
        source_document_id=None,  # no single legacy doc, relies on chapter_id chunks + sync
        start_page=1,
        end_page=3,
        start_chunk_index=None,
        end_chunk_index=None,
        source_mode="syllabus_outline",
        status="pending",
        generating_started_at=None,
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
    chapter_repo.list_by_course = AsyncMock(return_value=[chapter])

    async def _update(ch: Any, **updates: Any) -> Any:
        for k, v in updates.items():
            setattr(ch, k, v)
        return ch

    chapter_repo.update = AsyncMock(side_effect=_update)
    chapter_repo.restore_status_on_abort = AsyncMock(return_value=True)

    async def _update_cas(
        *,
        course_id: uuid.UUID,
        chapter_id: uuid.UUID,
        user_id: uuid.UUID,
        expected_generation_seq: int,
        start_content_version: int,
        **updates: Any,
    ) -> Any:
        return await _update(
            chapter,
            **updates,
            generating_started_at=None,
            is_edited=False,
            summary_based_on_version=start_content_version,
        )

    chapter_repo.update_summary_cas = AsyncMock(side_effect=_update_cas)

    summary_repo = MagicMock()
    existing_summary = SimpleNamespace(
        id=uuid.uuid4(),
        overview="Overview",
        key_concepts=[],
        source_document_ids=[],
        model_name="deepseek-flash",
        status="completed",
        is_edited=False,
        clo_ids=[],
        summary_scope_mode="document_outline",
    )
    summary_repo.get_by_course_id = AsyncMock(return_value=existing_summary)
    summary_repo.upsert_summary = AsyncMock()

    multi_chunks = [
        (SimpleNamespace(id=uuid.uuid4(), chunk_index=0, page_number=1, content="Textbook ch1"), "textbook"),
        (SimpleNamespace(id=uuid.uuid4(), chunk_index=0, page_number=1, content="Slide ch1"), "lecture"),
    ]

    class _PrimaryChunkRepo:
        async def get_text_chunks_with_role_by_chapter(
            self,
            *,
            user_id: uuid.UUID,
            chapter_id: uuid.UUID,
        ) -> list[tuple[Any, str]]:
            del user_id, chapter_id
            return multi_chunks

        async def get_text_chunks_by_document(self, _doc_id: uuid.UUID) -> list[Any]:
            raise AssertionError("Legacy doc read must not run when primary chapter_id chunks exist")

    captured_roles: list[str] = []

    svc = ChapterService(
        course_repo=course_repo,
        chapter_repo=chapter_repo,
        chunk_repo=_PrimaryChunkRepo(),  # type: ignore[arg-type]
        summary_repo=summary_repo,
    )

    async def _fake_gen(**kwargs: Any) -> tuple[GeneratedChapterContent, str, float, str]:
        for c in kwargs["chunks"]:
            captured_roles.append(c.document_role)
        return (
            GeneratedChapterContent(
                title="Chuong 1",
                short_description="Short",
                detailed_summary="Multi-doc summary",
                key_topics=["T1"],
                key_concepts=[ChapterConceptItem(concept="C1", definition="D1")],
            ),
            "ready",
            0.9,
            "high",
        )

    monkeypatch.setattr(svc, "_generate_chapter_summary", _fake_gen)
    dto = await svc.summarize_chapter(user_id=user_id, course_id=course_id, chapter_id=chapter_id)
    assert dto.status == "ready"
    assert captured_roles == ["textbook", "lecture"]
    # _sync_course_summary_chapters ran even though source_document_id is None
    summary_repo.upsert_summary.assert_awaited_once()

    # 2. Empty chapter (no chapter_id chunks & no legacy doc) raises ChapterEmptySourceError
    class _EmptyChunkRepo:
        async def get_text_chunks_with_role_by_chapter(
            self,
            *,
            user_id: uuid.UUID,
            chapter_id: uuid.UUID,
        ) -> list[tuple[Any, str]]:
            del user_id, chapter_id
            return []

        async def get_text_chunks_by_document(self, _doc_id: uuid.UUID) -> list[Any]:
            return []

    svc_empty = ChapterService(
        course_repo=course_repo,
        chapter_repo=chapter_repo,
        chunk_repo=_EmptyChunkRepo(),  # type: ignore[arg-type]
        summary_repo=summary_repo,
    )
    with pytest.raises(ChapterEmptySourceError):
        await svc_empty.summarize_chapter(user_id=user_id, course_id=course_id, chapter_id=chapter_id)

    # 3. Legacy fallback works when primary is empty and source_document_id is set
    chapter.source_document_id = uuid.uuid4()
    chapter.start_chunk_index = 1
    chapter.end_chunk_index = 2

    class _FallbackChunkRepo:
        async def get_text_chunks_with_role_by_chapter(
            self,
            *,
            user_id: uuid.UUID,
            chapter_id: uuid.UUID,
        ) -> list[tuple[Any, str]]:
            del user_id, chapter_id
            return []

        async def get_text_chunks_by_document(self, _doc_id: uuid.UUID) -> list[Any]:
            return [
                SimpleNamespace(id=uuid.uuid4(), chunk_index=0, page_number=1, content="Other ch"),
                SimpleNamespace(id=uuid.uuid4(), chunk_index=1, page_number=2, content="Target 1"),
                SimpleNamespace(id=uuid.uuid4(), chunk_index=2, page_number=3, content="Target 2"),
            ]

    captured_fallback_texts: list[str] = []

    async def _fake_gen_fallback(**kwargs: Any) -> tuple[GeneratedChapterContent, str, float, str]:
        captured_fallback_texts.extend(c.content for c in kwargs["chunks"])
        return (
            GeneratedChapterContent(
                title="Chuong 1",
                short_description="Short",
                detailed_summary="Fallback summary",
                key_topics=[],
                key_concepts=[],
            ),
            "ready",
            0.9,
            "high",
        )

    svc_fb = ChapterService(
        course_repo=course_repo,
        chapter_repo=chapter_repo,
        chunk_repo=_FallbackChunkRepo(),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(svc_fb, "_generate_chapter_summary", _fake_gen_fallback)
    fb_dto = await svc_fb.summarize_chapter(user_id=user_id, course_id=course_id, chapter_id=chapter_id)
    assert fb_dto.status == "ready"
    assert captured_fallback_texts == ["Target 1", "Target 2"]


# ---------------------------------------------------------------------------
# Unit tests: Celery worker lock retry backoff & skip re-embedding on retry
# ---------------------------------------------------------------------------


def test_ingest_document_task_lock_timeout_retry_backoff_and_skip_reembed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ingest_document_task skips re-embedding already embedded docs, adds jittered backoff,
    and marks status='failed' (CHAPTER_LOCK_TIMEOUT, chapters_processed_at=None) when retries exhaust."""
    from celery.exceptions import MaxRetriesExceededError

    from app.services.chapter_service import DEFAULT_WORKER_LOCK_TIMEOUT_MS
    from app.services.document_service import DocumentService
    from app.worker.tasks import document_tasks

    assert DEFAULT_WORKER_LOCK_TIMEOUT_MS == 5_000

    doc_id = uuid.uuid4()
    user_id = uuid.uuid4()
    course_id = uuid.uuid4()

    embedded_doc = SimpleNamespace(
        id=doc_id,
        user_id=user_id,
        course_id=course_id,
        status="embedded",
        total_chunks=4,
        document_role="lecture",
        processing_error_code=None,
        chapters_processed_at=None,
    )

    mock_doc_repo = MagicMock()
    mock_doc_repo.session = None
    mock_doc_repo.get_by_id_and_user = AsyncMock(return_value=embedded_doc)

    async def _doc_update(doc: Any, **updates: Any) -> Any:
        for k, v in updates.items():
            setattr(doc, k, v)
        return doc

    mock_doc_repo.update = AsyncMock(side_effect=_doc_update)
    mock_storage = MagicMock()
    mock_storage.download_file = MagicMock(side_effect=AssertionError("Must not download MinIO binary on retry"))
    mock_embedder = MagicMock()
    mock_embedder.aembed_batch = AsyncMock(side_effect=AssertionError("Must not re-embed on lock-timeout retry"))

    real_doc_svc = DocumentService(
        document_repo=mock_doc_repo,
        course_repo=MagicMock(),
        storage_client=mock_storage,
        chunk_repo=MagicMock(),
        embedding_adapter=mock_embedder,
    )
    mock_chapter_svc = MagicMock()
    mock_chapter_svc.process_document_post_ingestion = AsyncMock(
        side_effect=ChapterLockTimeoutError("course locked")
    )

    fake_session = MagicMock()
    fake_session.commit = AsyncMock()
    fake_session.rollback = AsyncMock()

    class _SessionCM:
        async def __aenter__(self) -> Any:
            return fake_session

        async def __aexit__(self, *args: Any) -> bool:
            del args
            return False

    monkeypatch.setattr(document_tasks, "async_session_factory", lambda: _SessionCM())
    monkeypatch.setattr(document_tasks, "DocumentRepository", lambda _s: mock_doc_repo)
    monkeypatch.setattr(document_tasks, "CourseRepository", lambda _s: MagicMock())
    monkeypatch.setattr(document_tasks, "DocumentChunkRepository", lambda _s: MagicMock())
    monkeypatch.setattr(document_tasks, "ChapterRepository", lambda _s: MagicMock())
    monkeypatch.setattr(document_tasks, "CourseSummaryRepository", lambda _s: MagicMock())
    monkeypatch.setattr(document_tasks, "get_storage_client", lambda: mock_storage)
    monkeypatch.setattr(document_tasks, "get_embedding_adapter", lambda: mock_embedder)
    monkeypatch.setattr(document_tasks, "get_extraction_service", lambda: MagicMock())
    monkeypatch.setattr(document_tasks, "get_chunking_service", lambda: MagicMock())
    monkeypatch.setattr(document_tasks, "get_gemini_adapter", lambda: MagicMock())
    monkeypatch.setattr(document_tasks, "get_prompt_sanitizer", lambda: MagicMock())
    monkeypatch.setattr(document_tasks, "DocumentService", lambda **kwargs: real_doc_svc)
    monkeypatch.setattr(document_tasks, "ChapterService", lambda **kwargs: mock_chapter_svc)
    monkeypatch.setattr(document_tasks, "run_async", lambda fn: __import__("asyncio").run(fn()))
    monkeypatch.setattr("app.clients.redis_client.get_redis_client", lambda: MagicMock())
    monkeypatch.setattr("app.repositories.clo_repo.CLORepository", lambda _s: MagicMock())
    monkeypatch.setattr("app.services.token_budget_service.TokenBudgetService", lambda **kw: MagicMock())

    retry_countdowns: list[int] = []

    class _RetryCalled(RuntimeError):
        pass

    class _FakeTaskSelf:
        def __init__(self, retries: int, max_retries: int = 10, raise_max_exc: bool = False) -> None:
            self.request = SimpleNamespace(retries=retries)
            self.max_retries = max_retries
            self._raise_max_exc = raise_max_exc

        def retry(self, *, exc: Exception, countdown: int) -> Any:
            del exc
            if self._raise_max_exc:
                raise MaxRetriesExceededError("exhausted")
            retry_countdowns.append(countdown)
            raise _RetryCalled()

    raw_fn = document_tasks.ingest_document_task.__wrapped__
    while hasattr(raw_fn, "__wrapped__"):
        raw_fn = raw_fn.__wrapped__

    for retry_idx in (0, 1, 6):
        fake_session.rollback.reset_mock()
        with pytest.raises(_RetryCalled):
            raw_fn(_FakeTaskSelf(retry_idx, max_retries=10), str(doc_id), str(user_id))
        fake_session.rollback.assert_awaited_once()

    assert 15 <= retry_countdowns[0] <= 25
    assert 30 <= retry_countdowns[1] <= 40
    assert retry_countdowns[2] == 300
    assert mock_doc_repo.update.await_count == 0
    mock_storage.download_file.assert_not_called()
    mock_embedder.aembed_batch.assert_not_awaited()

    # Retries exhausted via retries >= max_retries -> marks failed with CHAPTER_LOCK_TIMEOUT
    fake_session.commit.reset_mock()
    mock_doc_repo.update.reset_mock()
    with pytest.raises(ChapterLockTimeoutError):
        raw_fn(_FakeTaskSelf(3, max_retries=3), str(doc_id), str(user_id))
    assert embedded_doc.status == "failed"
    assert embedded_doc.processing_error_code == "CHAPTER_LOCK_TIMEOUT"
    assert embedded_doc.chapters_processed_at is None
    fake_session.commit.assert_awaited_once()

    # Retries exhausted via Celery MaxRetriesExceededError -> also marks failed explicitly
    embedded_doc.status = "embedded"
    embedded_doc.processing_error_code = None
    fake_session.commit.reset_mock()
    with pytest.raises(ChapterLockTimeoutError):
        raw_fn(_FakeTaskSelf(2, max_retries=3, raise_max_exc=True), str(doc_id), str(user_id))
    assert embedded_doc.status == "failed"
    assert embedded_doc.processing_error_code == "CHAPTER_LOCK_TIMEOUT"
    assert embedded_doc.chapters_processed_at is None
    fake_session.commit.assert_awaited_once()


# ---------------------------------------------------------------------------
# Real Postgres 16 tests: deterministic multi-doc ordering & batched backfill
# ---------------------------------------------------------------------------


@pytest.mark.postgres
@pytest.mark.asyncio
async def test_postgres_multidoc_deterministic_order_and_backfill_chapter_links(
    tmp_path: Path,
) -> None:
    """Verify deterministic chunk ordering with equal created_at AND end-to-end backfill_chapter_links
    (dry-run, non-overlapping backfill, overlap detection, dual QuestionBank match, idempotency)."""
    db_url = _resolve_test_db_url()
    if not db_url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("REQUIRE_POSTGRES_TESTS=1 but PostgreSQL test database URL is unavailable")
        pytest.skip("PostgreSQL test database unavailable")

    engine = create_async_engine(db_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    user_id = uuid.uuid4()
    course_id = uuid.uuid4()

    # Use explicit UUIDs where doc_first < doc_second to test deterministic tie-break on identical created_at
    u1, u2 = sorted([uuid.uuid4(), uuid.uuid4()])
    doc_tb_id = u1
    doc_lec_id = u2
    doc_overlap_id = uuid.uuid4()
    doc_narrow_overlap_id = uuid.uuid4()
    doc_sole_id = uuid.uuid4()

    ch1_id = uuid.uuid4()
    ch2_id = uuid.uuid4()
    ch3_id = uuid.uuid4()
    ch4_overlap_a_id = uuid.uuid4()
    ch5_overlap_b_id = uuid.uuid4()
    ch6_wide_id = uuid.uuid4()
    ch7_narrow_id = uuid.uuid4()

    bank_match_id = uuid.uuid4()
    bank_drift_id = uuid.uuid4()
    bank_contra_id = uuid.uuid4()

    same_ts = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)

    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, is_active, is_email_verified, current_plan_code) "
                    "VALUES (:uid, :email, 'hash', true, true, 'free')"
                ),
                {"uid": user_id, "email": f"bf_{user_id.hex[:8]}@edusense.test"},
            )
            await conn.execute(
                text(
                    "INSERT INTO courses (id, user_id, name, status) "
                    "VALUES (:cid, :uid, 'Backfill Course', 'active')"
                ),
                {"cid": course_id, "uid": user_id},
            )
            for did, title, role in [
                (doc_tb_id, "Textbook A", "textbook"),
                (doc_lec_id, "Lecture Tie", "lecture"),
                (doc_overlap_id, "Overlap Doc", "textbook"),
                (doc_narrow_overlap_id, "Narrow Overlap Doc", "textbook"),
                (doc_sole_id, "Sole Lecture Doc", "lecture"),
            ]:
                await conn.execute(
                    text(
                        "INSERT INTO documents (id, user_id, course_id, title, original_file_name, "
                        "storage_object_key, file_type, file_size_bytes, status, document_role, created_at) "
                        "VALUES (:did, :uid, :cid, :t, 'f.pdf', :k, 'application/pdf', 64, 'pending', :role, :ts)"
                    ),
                    {
                        "did": did,
                        "uid": user_id,
                        "cid": course_id,
                        "t": title,
                        "k": f"docs/{did}.pdf",
                        "role": role,
                        "ts": same_ts,
                    },
                )

            # Chapters:
            # - ch1 & ch2 split doc_tb_id [0..1] and [2..3] cleanly
            # - ch3 owns doc_sole_id with NULL chunk range (single chapter on doc -> safe backfill)
            # - ch4 & ch5 overlap on doc_overlap_id [0..2] vs [1..3] (equal span=2 -> ch4 wins 1..2)
            # - ch6 & ch7 overlap on doc_narrow_overlap_id [0..3] vs [1..2] -> narrower ch7 wins 1..2!
            for chid, idx, title, did, sc, ec, mode in [
                (ch1_id, 1, "Chuong 1: Nhap mon", doc_tb_id, 0, 1, "textbook_toc"),
                (ch2_id, 2, "Chuong 2: Phat trien", doc_tb_id, 2, 3, "textbook_toc"),
                (ch3_id, 3, "Bai 3: Slide le", doc_sole_id, None, None, "lecture_1to1"),
                (ch4_overlap_a_id, 4, "Overlap A", doc_overlap_id, 0, 2, "textbook_toc"),
                (ch5_overlap_b_id, 5, "Overlap B", doc_overlap_id, 1, 3, "textbook_toc"),
                (ch6_wide_id, 6, "Wide Ch", doc_narrow_overlap_id, 0, 3, "textbook_toc"),
                (ch7_narrow_id, 7, "Narrow Ch", doc_narrow_overlap_id, 1, 2, "textbook_toc"),
            ]:
                await conn.execute(
                    text(
                        "INSERT INTO course_chapters (id, course_id, user_id, source_document_id, "
                        "chapter_index, title, start_chunk_index, end_chunk_index, source_mode, origin_mode, status) "
                        "VALUES (:chid, :cid, :uid, :did, :idx, :t, :sc, :ec, :sm, :om, 'pending')"
                    ),
                    {
                        "chid": chid,
                        "cid": course_id,
                        "uid": user_id,
                        "did": did,
                        "idx": idx,
                        "t": title,
                        "sc": sc,
                        "ec": ec,
                        "sm": mode,
                        "om": mode,
                    },
                )

            # Chunks on doc_tb_id (4), doc_sole_id (2), doc_overlap_id (4), doc_narrow_overlap_id (4)
            for did, count in [(doc_tb_id, 4), (doc_sole_id, 2), (doc_overlap_id, 4), (doc_narrow_overlap_id, 4)]:
                for cidx in range(count):
                    await conn.execute(
                        text(
                            "INSERT INTO document_chunks (id, document_id, chunk_index, content, page_number) "
                            "VALUES (:ckid, :did, :cidx, :txt, :pg)"
                        ),
                        {
                            "ckid": uuid.uuid4(),
                            "did": did,
                            "cidx": cidx,
                            "txt": f"Doc {did} chunk {cidx}",
                            "pg": cidx + 1,
                        },
                    )

            # Chunks for deterministic ordering check on ch2_id (equal created_at, two docs)
            for idx in range(2):
                await conn.execute(
                    text(
                        "INSERT INTO document_chunks (id, document_id, chapter_id, chunk_index, content, page_number) "
                        "VALUES (:ckid, :did, :chid, :cidx, :txt, 1)"
                    ),
                    {
                        "ckid": uuid.uuid4(),
                        "did": doc_lec_id,
                        "chid": ch2_id,
                        "cidx": idx,
                        "txt": f"Lec chunk {idx}",
                    },
                )

            # 3 QuestionBanks: strict match, name drift, and questions-majority contradiction
            for bid, bname, idx, cname in [
                (bank_match_id, "Bank Match", 1, "  CHUONG 1:   nhap mon "),
                (bank_drift_id, "Bank Drift", 1, "Chuong 1: Ten da doi"),
                (bank_contra_id, "Bank Contra", 2, "Chuong 2: Phat trien"),
            ]:
                await conn.execute(
                    text(
                        "INSERT INTO question_banks "
                        "(id, user_id, course_id, name, bank_type, chapter_index, chapter_name) "
                        "VALUES (:bid, :uid, :cid, :bname, 'document', :idx, :cname)"
                    ),
                    {"bid": bid, "uid": user_id, "cid": course_id, "bname": bname, "idx": idx, "cname": cname},
                )

            # Seed majority question.chapter_id pointing to ch1_id inside bank_contra (whose index/name say ch2!)
            await conn.execute(
                text(
                    "INSERT INTO questions (id, question_bank_id, course_id, chapter_id, question_type, content, "
                    "options, correct_answer) "
                    "VALUES (:qid, :bid, :cid, :chid, 'short_answer', 'Test Q', NULL, 'Ans')"
                ),
                {"qid": uuid.uuid4(), "bid": bank_contra_id, "cid": course_id, "chid": ch1_id},
            )

        # 1. Dry-run makes zero modifications and reports deterministic overlap precedence
        report_path = tmp_path / "backfill_report.json"
        dry_report = await run_backfill(
            session_factory=session_factory,
            dry_run=True,
            course_id=course_id,
            batch_size=2,
            run_vacuum=True,
            vacuum_engine=engine,
            report_file=report_path,
        )
        assert dry_report.chunks_updated == 14  # 4 (tb) + 2 (sole) + 4 (equal-span) + 4 (narrow)
        assert dry_report.chunks_resolved_overlap == 4  # 2 indices on each overlap doc
        assert dry_report.chunks_skipped_overlap == 0
        assert dry_report.vacuum_executed is False  # dry_run must not VACUUM
        assert dry_report.question_banks_updated == 1
        assert dry_report.question_banks_skipped == 2
        assert len(dry_report.overlapping_ranges) == 2
        assert len(dry_report.partially_overlapped_chapters) == 4
        partial_by_ch = {entry["chapter_index"]: entry for entry in dry_report.partially_overlapped_chapters}
        assert partial_by_ch[4]["won_overlap_indices"] == [1, 2]
        assert partial_by_ch[5]["lost_overlap_indices"] == [1, 2]
        assert partial_by_ch[7]["won_overlap_indices"] == [1, 2]
        assert partial_by_ch[7]["overlap_kind"] == "partial"
        assert partial_by_ch[6]["lost_overlap_indices"] == [1, 2]
        assert partial_by_ch[6]["overlap_kind"] == "partial"
        assert report_path.exists()

        async with engine.begin() as conn:
            still_null = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM document_chunks WHERE document_id = :did AND chapter_id IS NULL"),
                    {"did": doc_tb_id},
                )
            ).scalar_one()
            assert still_null == 4

        # 2. Real backfill run applies deterministic updates + VACUUM ANALYZE on AUTOCOMMIT connection
        real_report = await run_backfill(
            session_factory=session_factory,
            dry_run=False,
            course_id=course_id,
            batch_size=2,
            run_vacuum=True,
            vacuum_engine=engine,
        )
        assert real_report.chunks_updated == 14
        assert real_report.chunks_resolved_overlap == 4
        assert real_report.vacuum_executed is True
        assert real_report.question_banks_updated == 1
        assert real_report.question_banks_skipped == 2

        async with engine.begin() as conn:
            tb_ch1_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM document_chunks WHERE document_id = :did AND chapter_id = :chid"),
                    {"did": doc_tb_id, "chid": ch1_id},
                )
            ).scalar_one()
            tb_ch2_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM document_chunks WHERE document_id = :did AND chapter_id = :chid"),
                    {"did": doc_tb_id, "chid": ch2_id},
                )
            ).scalar_one()
            sole_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM document_chunks WHERE document_id = :did AND chapter_id = :chid"),
                    {"did": doc_sole_id, "chid": ch3_id},
                )
            ).scalar_one()
            ov_rows = (
                await conn.execute(
                    text(
                        "SELECT chunk_index, chapter_id FROM document_chunks "
                        "WHERE document_id = :did ORDER BY chunk_index ASC"
                    ),
                    {"did": doc_overlap_id},
                )
            ).all()
            narrow_rows = (
                await conn.execute(
                    text(
                        "SELECT chunk_index, chapter_id FROM document_chunks "
                        "WHERE document_id = :did ORDER BY chunk_index ASC"
                    ),
                    {"did": doc_narrow_overlap_id},
                )
            ).all()
            assert tb_ch1_cnt == 2
            assert tb_ch2_cnt == 2
            assert sole_cnt == 2
            # Equal span [0..2] ch4 vs [1..3] ch5 -> smaller chapter_index (ch4) wins indices 1..2; 0 NULL left
            assert [(r[0], r[1]) for r in ov_rows] == [
                (0, ch4_overlap_a_id),
                (1, ch4_overlap_a_id),
                (2, ch4_overlap_a_id),
                (3, ch5_overlap_b_id),
            ]
            # Wide [0..3] ch6 vs narrow [1..2] ch7 -> narrower ch7 wins indices 1..2
            assert [(r[0], r[1]) for r in narrow_rows] == [
                (0, ch6_wide_id),
                (1, ch7_narrow_id),
                (2, ch7_narrow_id),
                (3, ch6_wide_id),
            ]

            banks_state = (
                await conn.execute(
                    text("SELECT id, chapter_id FROM question_banks WHERE course_id = :cid"),
                    {"cid": course_id},
                )
            ).all()
            bank_map = {row[0]: row[1] for row in banks_state}
            assert bank_map[bank_match_id] == ch1_id
            assert bank_map[bank_drift_id] is None
            assert bank_map[bank_contra_id] is None

        reasons = {entry["question_bank_id"]: entry["reason"] for entry in real_report.unmatched_question_banks}
        assert reasons[str(bank_drift_id)] == "chapter_name_mismatch"
        assert reasons[str(bank_contra_id)] == "question_majority_mismatch"

        # 3. Verify deterministic ordering (Document.created_at ASC, Document.id ASC, chunk_index ASC)
        async with AsyncSession(engine, expire_on_commit=False) as read_sess:
            chunk_repo = DocumentChunkRepository(read_sess)
            ordered_rows = await chunk_repo.get_text_chunks_with_role_by_chapter(
                user_id=user_id,
                chapter_id=ch2_id,
            )
            assert [(r[0].document_id, r[0].chunk_index, r[1]) for r in ordered_rows] == [
                (doc_tb_id, 2, "textbook"),
                (doc_tb_id, 3, "textbook"),
                (doc_lec_id, 0, "lecture"),
                (doc_lec_id, 1, "lecture"),
            ]

        # 4. Second run is completely idempotent (0 updates)
        second_report = await run_backfill(
            session_factory=session_factory,
            dry_run=False,
            course_id=course_id,
            batch_size=2,
        )
        assert second_report.chunks_updated == 0
        assert second_report.question_banks_updated == 0
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
        await engine.dispose()
