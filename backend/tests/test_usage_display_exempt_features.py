"""Regression tests: UsageService student summary hides NON_DAILY_BUDGET_FEATURES."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.ai_types import NON_DAILY_BUDGET_FEATURES
from app.models.ai_usage import AIUsageLog
from app.repositories.ai_usage_repo import AIUsageRepository
from app.services.usage_service import UsageService


class _AsyncSessionShim:
    """Thin async adapter over sync SQLAlchemy Session so real Select statements run on sqlite3."""

    def __init__(self, sync_session: Session) -> None:
        self._sync = sync_session

    async def execute(self, stmt):
        return self._sync.execute(stmt)


def _create_usage_table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE ai_usage_logs (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    conversation_id TEXT NULL,
                    message_id TEXT NULL,
                    feature TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    prompt_tokens INTEGER NOT NULL,
                    completion_tokens INTEGER NOT NULL,
                    total_tokens INTEGER NOT NULL,
                    estimated_cost NUMERIC NOT NULL,
                    latency_ms INTEGER NULL,
                    request_status TEXT NOT NULL,
                    error_message TEXT NULL,
                    confidence_score REAL NULL,
                    confidence_level TEXT NULL,
                    confidence_breakdown TEXT NULL,
                    provider_used TEXT NULL,
                    fallback_reason TEXT NULL,
                    created_at TIMESTAMP NOT NULL
                )
                """
            )
        )


@pytest.mark.asyncio
async def test_daily_used_excludes_non_daily_budget_features_while_keeping_breakdown() -> None:
    """Exempt system features (chapter_toc_split, syllabus_extraction) are excluded from student usage summary."""
    assert {"chapter_toc_split", "syllabus_extraction"}.issubset(NON_DAILY_BUDGET_FEATURES)

    engine = create_engine("sqlite:///:memory:")
    _create_usage_table(engine)

    now = datetime.now(UTC)
    uid = uuid.uuid4()

    with Session(engine) as sync_session:
        sync_session.add_all(
            [
                AIUsageLog(
                    id=uuid.uuid4(),
                    user_id=uid,
                    feature="chapter_toc_split",
                    provider="deepseek",
                    provider_used="deepseek",
                    model_name="deepseek-flash",
                    prompt_tokens=6123,
                    completion_tokens=2626,
                    total_tokens=8749,
                    estimated_cost=Decimal("0.003257"),
                    latency_ms=10351,
                    request_status="success",
                    created_at=now,
                ),
                AIUsageLog(
                    id=uuid.uuid4(),
                    user_id=uid,
                    feature="syllabus_extraction",
                    provider="deepseek",
                    provider_used="deepseek",
                    model_name="deepseek-flash",
                    prompt_tokens=3000,
                    completion_tokens=500,
                    total_tokens=3500,
                    estimated_cost=Decimal("0.001500"),
                    latency_ms=4200,
                    request_status="success",
                    created_at=now,
                ),
                AIUsageLog(
                    id=uuid.uuid4(),
                    user_id=uid,
                    feature="course_summary",
                    provider="deepseek",
                    provider_used="deepseek",
                    model_name="deepseek-flash",
                    prompt_tokens=3542,
                    completion_tokens=5239,
                    total_tokens=8781,
                    estimated_cost=Decimal("0.006371"),
                    latency_ms=18305,
                    request_status="success",
                    created_at=now,
                ),
                AIUsageLog(
                    id=uuid.uuid4(),
                    user_id=uid,
                    feature="chapter_summary",
                    provider="deepseek",
                    provider_used="deepseek",
                    model_name="deepseek-flash",
                    prompt_tokens=5342,
                    completion_tokens=6565,
                    total_tokens=11907,
                    estimated_cost=Decimal("0.009217"),
                    latency_ms=23802,
                    request_status="success",
                    created_at=now,
                ),
            ]
        )
        sync_session.commit()

        repo = AIUsageRepository(_AsyncSessionShim(sync_session))  # type: ignore[arg-type]
        token_budget_svc = MagicMock()
        token_budget_svc.resolve_daily_budget.return_value = 25000
        token_budget_svc.get_daily_usage = AsyncMock(return_value=(20688, 25000))

        svc = UsageService(usage_repo=repo, token_budget_service=token_budget_svc)
        dto = await svc.get_user_usage_summary(user_id=uid, plan_code="free", days=30)

        # Also verify fallback path when Redis has 0 / is not used: DB today_tokens alone is 20,688
        svc_no_redis = UsageService(usage_repo=repo, token_budget_service=None)
        dto_db_only = await svc_no_redis.get_user_usage_summary(user_id=uid, plan_code="free", days=30)

        # Default get_user_summary (internal/admin accounting) retains all 4 requests & 32,937 tokens
        raw_summary = await repo.get_user_summary(user_id=uid, days=30)

    engine.dispose()

    assert dto.daily_tokens_used == 20688
    assert dto.daily_token_budget == 25000
    assert dto_db_only.daily_tokens_used == 20688

    # Student-facing 30-day totals & breakdowns match quota-charged features only
    assert dto.total_tokens == 20688
    assert dto.total_requests == 2
    assert dto.estimated_cost == round(0.006371 + 0.009217, 6)

    by_feat = {item.feature: item.total_tokens for item in dto.by_feature}
    assert by_feat == {
        "chapter_summary": 11907,
        "course_summary": 8781,
    }
    by_prov = {item.provider: (item.total_requests, item.total_tokens) for item in dto.by_provider}
    assert by_prov == {"deepseek": (2, 20688)}

    assert raw_summary.total_requests == 4
    assert raw_summary.total_tokens == 32937


@pytest.mark.asyncio
async def test_daily_used_unchanged_for_user_with_only_chargeable_features() -> None:
    """User with only quota-charged features keeps identical daily_tokens_used."""
    engine = create_engine("sqlite:///:memory:")
    _create_usage_table(engine)

    now = datetime.now(UTC)
    uid = uuid.uuid4()

    with Session(engine) as sync_session:
        sync_session.add_all(
            [
                AIUsageLog(
                    id=uuid.uuid4(),
                    user_id=uid,
                    feature="course_summary",
                    provider="deepseek",
                    provider_used="deepseek",
                    model_name="deepseek-flash",
                    prompt_tokens=3542,
                    completion_tokens=5239,
                    total_tokens=8781,
                    estimated_cost=Decimal("0.006371"),
                    latency_ms=18305,
                    request_status="success",
                    created_at=now,
                ),
                AIUsageLog(
                    id=uuid.uuid4(),
                    user_id=uid,
                    feature="rag",
                    provider="deepseek",
                    provider_used="deepseek",
                    model_name="deepseek-flash",
                    prompt_tokens=2800,
                    completion_tokens=400,
                    total_tokens=3200,
                    estimated_cost=Decimal("0.001300"),
                    latency_ms=1500,
                    request_status="success",
                    created_at=now,
                ),
            ]
        )
        sync_session.commit()

        repo = AIUsageRepository(_AsyncSessionShim(sync_session))  # type: ignore[arg-type]
        token_budget_svc = MagicMock()
        token_budget_svc.resolve_daily_budget.return_value = 25000
        token_budget_svc.get_daily_usage = AsyncMock(return_value=(11981, 25000))

        svc = UsageService(usage_repo=repo, token_budget_service=token_budget_svc)
        dto = await svc.get_user_usage_summary(user_id=uid, plan_code="free", days=30)

    engine.dispose()

    assert dto.daily_tokens_used == 11981
    assert dto.total_tokens == 11981
    assert {item.feature: item.total_tokens for item in dto.by_feature} == {
        "course_summary": 8781,
        "rag": 3200,
    }
