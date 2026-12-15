# Post-Defense Technical Backlog

## 1. Alembic Migration `0023` Sequence Collision (`fix/dashboard-past-events-and-manual-schedule` vs `feature/chapter-decoupling`)

- **Collision:**
  - Branch `fix/dashboard-past-events-and-manual-schedule` adds `backend/migrations/versions/0023_add_exam_schedule_type.py` (`revision = "0023_add_exam_schedule_type"`, `down_revision = "0022_add_search_hotpath_indexes"`).
  - Branch `feature/chapter-decoupling` adds `0023_chapter_decoupling_expand` with the same `0023` file prefix and `down_revision = "0022_add_search_hotpath_indexes"`.
- **Action Required Before Merging Both Branches Into `main`:**
  - Do NOT merge both branches into `main` without resolving the dual Alembic head.
  - Re-sequence the second-to-land migration file prefix to `0024_*` and update its `down_revision` to the first-merged `0023_*` revision ID (or generate an explicit `alembic merge heads` revision), then verify `alembic heads` reports a single head before running `alembic upgrade head`.
