"""TDD tests for _extract_textbook_toc heading-title post-processing (hotfix/toc-chapter-title)."""

from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.chapter_service import (
    ChapterService,
    ExtractedTextbookTOC,
    TextbookTOCEntry,
)
from app.services.sanitizer import PromptSanitizer


def _chunk(idx: int, page: int, content: str) -> SimpleNamespace:
    return SimpleNamespace(chunk_index=idx, page_number=page, content=content)


def _make_service(llm_chapters: list[TextbookTOCEntry]) -> ChapterService:
    gemini = MagicMock()
    gemini.model = "deepseek-flash"
    gemini.agenerate_structured = AsyncMock(
        return_value=ExtractedTextbookTOC(chapters=llm_chapters)
    )
    return ChapterService(
        course_repo=MagicMock(),
        chapter_repo=MagicMock(),
        chunk_repo=MagicMock(),
        gemini_adapter=gemini,
        sanitizer=PromptSanitizer(),
    )


@pytest.mark.asyncio
async def test_pos361_replaces_preface_titles_for_chapters_1_to_3_and_keeps_boundaries(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Real POS361 snippets: chapters 1-3 get true 'CHƯƠNG 1/2/3: ...' titles, 4-6 stay unchanged, bounds intact."""
    chunks = [
        _chunk(0, 1, "ĐẠI HỌC DUY TÂN\nKHOA KHOA HỌC XÃ HỘI & NHÂN VĂN\nBỘ MÔN: LÝ LUẬN CHÍNH TRỊ"),
        _chunk(1, 2, "MỤC LỤC"),
        _chunk(
            2,
            3,
            "MỞ ĐẦU\nTập bài giảng môn Tư tưởng Hồ Chí Minh được biên soạn dựa trên cơ sở đề cương môn học.",
        ),
        _chunk(
            8,
            4,
            "CHƯƠNG 1: KHÁI NIỆM, ĐỐI TƯỢNG, PHƯƠNG PHÁP NGHIÊN CỨU VÀ Ý NGHĨA HỌC TẬP MÔN TƯ TƯỞNG HỒ CHÍ MINH\n"
            "1. Về kiến thức: Góp phần trang bị cho sinh viên những kiến thức cơ bản.",
        ),
        _chunk(
            26,
            5,
            "CHƯƠNG 2: CƠ SỞ, QUÁ TRÌNH HÌNH THÀNH VÀ PHÁT TRIỂN TƯ TƯỞNG HỒ CHÍ MINH\n"
            "1. Về kiến thức: Giúp cho sinh viên hiểu rõ cơ sở thực tiễn, cơ sở lý luận.",
        ),
        _chunk(
            91,
            6,
            "CHƯƠNG 3: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐỘC LẬP DÂN TỘC VÀ CHỦ NGHĨA XÃ HỘI\n"
            "1. Về kiến thức: Giúp cho sinh viên nhận thức được bản chất khoa học.",
        ),
        _chunk(
            182,
            7,
            "CHƯƠNG 4: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẢNG CỘNG SẢN VIỆT NAM VÀ NHÀ NƯỚC CỦA NHÂN DÂN, "
            "DO NHÂN DÂN, VÌ NHÂN DÂN\n"
            "1. Về kiến thức: Trang bị cho sinh viên kiến thức cơ bản.",
        ),
        _chunk(
            264,
            8,
            "CHƯƠNG 5: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẠI ĐOÀN KẾT TOÀN DÂN TỘC VÀ ĐOÀN KẾT QUỐC TẾ\n"
            "1. Về kiến thức: Trang bị cho sinh viên những quan điểm cơ bản.",
        ),
        _chunk(
            327,
            9,
            "CHƯƠNG 6: TƯ TƯỞNG HỒ CHÍ MINH VỀ VĂN HÓA, ĐẠO ĐỨC, CON NGƯỜI\n"
            "1. Về kiến thức: Cung cấp cho sinh viên kiến thức cơ bản.",
        ),
        _chunk(429, 9, "Tài liệu tham khảo cuối giáo trình."),
    ]

    # Simulate exact LLM bug observed on Production for course 89b070a7:
    # preface titles on chapters 1-3, real titles on chapters 4-6.
    llm_entries = [
        TextbookTOCEntry(
            title="Mở đầu: Mục đích biên soạn và định hướng của tập bài giảng",
            start_chunk_index=0,
            end_chunk_index=25,
            start_page=4,
            end_page=5,
        ),
        TextbookTOCEntry(
            title="Mục tiêu chung của môn học",
            start_chunk_index=26,
            end_chunk_index=90,
            start_page=5,
            end_page=6,
        ),
        TextbookTOCEntry(
            title="Phương pháp dạy và học môn Tư tưởng Hồ Chí Minh",
            start_chunk_index=91,
            end_chunk_index=181,
            start_page=6,
            end_page=7,
        ),
        TextbookTOCEntry(
            title=(
                "CHƯƠNG 4: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẢNG CỘNG SẢN VIỆT NAM VÀ NHÀ NƯỚC CỦA NHÂN DÂN, "
                "DO NHÂN DÂN, VÌ NHÂN DÂN"
            ),
            start_chunk_index=182,
            end_chunk_index=263,
            start_page=7,
            end_page=8,
        ),
        TextbookTOCEntry(
            title="CHƯƠNG 5: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẠI ĐOÀN KẾT TOÀN DÂN TỘC VÀ ĐOÀN KẾT QUỐC TẾ",
            start_chunk_index=264,
            end_chunk_index=326,
            start_page=8,
            end_page=9,
        ),
        TextbookTOCEntry(
            title="CHƯƠNG 6: TƯ TƯỞNG HỒ CHÍ MINH VỀ VĂN HÓA, ĐẠO ĐỨC, CON NGƯỜI",
            start_chunk_index=327,
            end_chunk_index=429,
            start_page=9,
            end_page=9,
        ),
    ]

    svc = _make_service(llm_entries)
    course = SimpleNamespace(id=uuid.uuid4(), name="Tư tưởng Hồ Chí Minh")
    doc = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), title="POS361.docx")

    with caplog.at_level(logging.INFO, logger="edusense.services.chapter"):
        result = await svc._extract_textbook_toc(course=course, document=doc, chunks=chunks)  # type: ignore[arg-type]

    assert [e.title for e in result] == [
        "CHƯƠNG 1: KHÁI NIỆM, ĐỐI TƯỢNG, PHƯƠNG PHÁP NGHIÊN CỨU VÀ Ý NGHĨA HỌC TẬP MÔN TƯ TƯỞNG HỒ CHÍ MINH",
        "CHƯƠNG 2: CƠ SỞ, QUÁ TRÌNH HÌNH THÀNH VÀ PHÁT TRIỂN TƯ TƯỞNG HỒ CHÍ MINH",
        "CHƯƠNG 3: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐỘC LẬP DÂN TỘC VÀ CHỦ NGHĨA XÃ HỘI",
        "CHƯƠNG 4: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẢNG CỘNG SẢN VIỆT NAM VÀ NHÀ NƯỚC CỦA NHÂN DÂN, DO NHÂN DÂN, VÌ NHÂN DÂN",
        "CHƯƠNG 5: TƯ TƯỞNG HỒ CHÍ MINH VỀ ĐẠI ĐOÀN KẾT TOÀN DÂN TỘC VÀ ĐOÀN KẾT QUỐC TẾ",
        "CHƯƠNG 6: TƯ TƯỞNG HỒ CHÍ MINH VỀ VĂN HÓA, ĐẠO ĐỨC, CON NGƯỜI",
    ]
    # Boundaries MUST remain completely untouched
    assert [(e.start_chunk_index, e.end_chunk_index, e.start_page, e.end_page) for e in result] == [
        (e.start_chunk_index, e.end_chunk_index, e.start_page, e.end_page) for e in llm_entries
    ]
    # Replacement log emitted for each of the 3 changed titles (and not for unchanged 4-6)
    title_logs = [rec.message for rec in caplog.records if "Replaced TOC chapter title" in rec.message]
    assert len(title_logs) == 3
    assert "Mở đầu:" in title_logs[0] and "CHƯƠNG 1:" in title_logs[0]
    assert "Mục tiêu chung" in title_logs[1] and "CHƯƠNG 2:" in title_logs[1]
    assert "Phương pháp dạy và học" in title_logs[2] and "CHƯƠNG 3:" in title_logs[2]


@pytest.mark.asyncio
async def test_document_without_chapter_headings_preserves_llm_titles_and_bounds() -> None:
    """When chunks contain no 'CHƯƠNG X' / heading lines, LLM titles and chunk ranges remain unchanged."""
    chunks = [
        _chunk(0, 1, "Tổng quan về thuật toán sắp xếp và độ phức tạp thời gian."),
        _chunk(10, 4, "Cây nhị phân tìm kiếm và bảng băm trong cấu trúc dữ liệu."),
    ]
    llm_entries = [
        TextbookTOCEntry(title="Thuật toán sắp xếp", start_chunk_index=0, end_chunk_index=9, start_page=1, end_page=3),
        TextbookTOCEntry(
            title="Cấu trúc cây và bảng băm",
            start_chunk_index=10,
            end_chunk_index=20,
            start_page=4,
            end_page=8,
        ),
    ]
    svc = _make_service(llm_entries)
    course = SimpleNamespace(id=uuid.uuid4(), name="DSA")
    doc = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), title="DSA.pdf")

    result = await svc._extract_textbook_toc(course=course, document=doc, chunks=chunks)  # type: ignore[arg-type]

    assert [e.title for e in result] == ["Thuật toán sắp xếp", "Cấu trúc cây và bảng băm"]
    assert [(e.start_chunk_index, e.end_chunk_index) for e in result] == [(0, 9), (10, 20)]


@pytest.mark.asyncio
async def test_inline_or_narrative_chapter_reference_not_used_as_title() -> None:
    """Narrative cross-references mentioning 'Chương 2' mid-sentence or as prose MUST NOT overwrite title."""
    chunks = [
        _chunk(0, 1, "CHƯƠNG 1: GIỚI THIỆU CHUNG\nNội dung nhập môn."),
        _chunk(
            10,
            5,
            "Như đã trình bày ở Chương 2 của giáo trình trước, các khái niệm cơ bản cần được ôn lại.\n"
            "Chương 2 đã phân tích chi tiết bối cảnh lịch sử của thời kỳ này trong suốt nhiều năm.\n"
            "Chương 2: " + ("Nội dung mô tả quá dài " * 12),
        ),
    ]
    llm_entries = [
        TextbookTOCEntry(title="Lời nói đầu", start_chunk_index=0, end_chunk_index=9, start_page=1, end_page=4),
        TextbookTOCEntry(
            title="Chủ đề 2: Phân tích bối cảnh",
            start_chunk_index=10,
            end_chunk_index=25,
            start_page=5,
            end_page=10,
        ),
    ]
    svc = _make_service(llm_entries)
    course = SimpleNamespace(id=uuid.uuid4(), name="Lịch sử")
    doc = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), title="LS.pdf")

    result = await svc._extract_textbook_toc(course=course, document=doc, chunks=chunks)  # type: ignore[arg-type]

    assert result[0].title == "CHƯƠNG 1: GIỚI THIỆU CHUNG"
    # Chapter 2 chunk only has inline reference, prose sentence, and >200-char line -> keep LLM title
    assert result[1].title == "Chủ đề 2: Phân tích bối cảnh"
    assert [(e.start_chunk_index, e.end_chunk_index) for e in result] == [(0, 9), (10, 25)]


@pytest.mark.asyncio
async def test_mismatched_chapter_number_heading_does_not_overwrite_title() -> None:
    """A heading whose chapter number does not match the chapter's 1-based order must not overwrite title."""
    chunks = [
        _chunk(0, 1, "CHƯƠNG 1: NHẬP MÔN\nNội dung."),
        _chunk(10, 5, "CHƯƠNG 5: PHẦN BỔ SUNG\nNội dung."),
    ]
    llm_entries = [
        TextbookTOCEntry(title="CHƯƠNG 1: NHẬP MÔN", start_chunk_index=0, end_chunk_index=9),
        TextbookTOCEntry(title="Nội dung phần hai", start_chunk_index=10, end_chunk_index=20),
    ]
    svc = _make_service(llm_entries)
    course = SimpleNamespace(id=uuid.uuid4(), name="Test")
    doc = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), title="Test.pdf")

    result = await svc._extract_textbook_toc(course=course, document=doc, chunks=chunks)  # type: ignore[arg-type]

    assert result[1].title == "Nội dung phần hai"
    assert [(e.start_chunk_index, e.end_chunk_index) for e in result] == [(0, 9), (10, 20)]


@pytest.mark.asyncio
async def test_multiline_wrapped_chapter_heading_joins_full_title_within_200_chars() -> None:
    """Titles wrapped across multiple lines are joined completely without pulling in body/subsections."""
    chunks = [
        _chunk(
            0,
            1,
            "CHƯƠNG 1:\n"
            "KHÁI NIỆM, ĐỐI TƯỢNG, PHƯƠNG PHÁP NGHIÊN CỨU\n"
            "VÀ Ý NGHĨA HỌC TẬP MÔN TƯ TƯỞNG HỒ CHÍ MINH\n"
            "1. Về kiến thức: Góp phần trang bị kiến thức cơ bản.",
        ),
        _chunk(
            20,
            5,
            "CHƯƠNG 2: CƠ SỞ,\n"
            "QUÁ TRÌNH HÌNH THÀNH VÀ PHÁT TRIỂN TƯ TƯỞNG HỒ CHÍ MINH\n"
            "B. NỘI DUNG\n"
            "I. Cơ sở thực tiễn.",
        ),
        _chunk(
            40,
            9,
            "CHƯƠNG 3: TIÊU ĐỀ NGẮN\n"
            + ("DÒNG TIẾP THEO QUÁ DÀI " * 10),
        ),
    ]
    llm_entries = [
        TextbookTOCEntry(title="Mở đầu", start_chunk_index=0, end_chunk_index=19),
        TextbookTOCEntry(title="Mục tiêu", start_chunk_index=20, end_chunk_index=39),
        TextbookTOCEntry(title="Phương pháp", start_chunk_index=40, end_chunk_index=60),
    ]
    svc = _make_service(llm_entries)
    course = SimpleNamespace(id=uuid.uuid4(), name="Tư tưởng Hồ Chí Minh")
    doc = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), title="POS361.pdf")

    result = await svc._extract_textbook_toc(course=course, document=doc, chunks=chunks)  # type: ignore[arg-type]

    assert result[0].title == (
        "CHƯƠNG 1: KHÁI NIỆM, ĐỐI TƯỢNG, PHƯƠNG PHÁP NGHIÊN CỨU "
        "VÀ Ý NGHĨA HỌC TẬP MÔN TƯ TƯỞNG HỒ CHÍ MINH"
    )
    assert result[1].title == "CHƯƠNG 2: CƠ SỞ, QUÁ TRÌNH HÌNH THÀNH VÀ PHÁT TRIỂN TƯ TƯỞNG HỒ CHÍ MINH"
    # Over-200-char continuation line is NOT appended
    assert result[2].title == "CHƯƠNG 3: TIÊU ĐỀ NGẮN"
    assert all(len(e.title) < 200 for e in result)
    assert [(e.start_chunk_index, e.end_chunk_index) for e in result] == [(0, 19), (20, 39), (40, 60)]
