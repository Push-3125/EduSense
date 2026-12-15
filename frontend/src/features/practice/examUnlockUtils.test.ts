import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  buildBankAttemptSummaryMap,
  EMPTY_BANK_ATTEMPT_SUMMARY,
  getCompletedBankIds,
  getExamUnlockStatus,
  getSubmittedBankIds,
  type AttemptLike,
  type ChapterUnlockLike,
} from './examUnlockUtils';
import type { PracticeQuestionBankDTO } from '../../types';

function makeBank(overrides: Partial<PracticeQuestionBankDTO>): PracticeQuestionBankDTO {
  return {
    id: 'b-1',
    user_id: 'user-1',
    name: 'Test Bank',
    course_id: 'course-1',
    bank_type: 'chapter',
    preset_type: 'chapter_review',
    created_at: '2026-11-18T00:00:00Z',
    updated_at: '2026-11-18T00:00:00Z',
    ...overrides,
  };
}

test('QĐ #1 & BS-06: midterm (Bài ôn tập) is always unlocked regardless of chapter progress', () => {
  const chapterBanks = [1, 2, 3].map((idx) =>
    makeBank({ id: `ch-${idx}`, chapter_index: idx }),
  );
  const midterm = makeBank({ id: 'mid', bank_type: 'course_preset', preset_type: 'midterm' });
  const allBanks = [...chapterBanks, midterm];
  const pendingChapters: ChapterUnlockLike[] = [
    { chapter_index: 1, status: 'pending', has_summary: false },
    { chapter_index: 2, status: 'pending', has_summary: false },
    { chapter_index: 3, status: 'pending', has_summary: false },
  ];

  const status = getExamUnlockStatus(midterm, allBanks, new Set(), pendingChapters);
  assert.equal(status.isLocked, false);
  assert.equal(status.lockReason, null);
});

test('QĐ #1: final (Bài tập tổng kết) requires 100% chapters summarized AND final chapter exercise completed', () => {
  const chapterBanks = [1, 2, 3].map((idx) =>
    makeBank({ id: `ch-${idx}`, chapter_index: idx }),
  );
  const finalBank = makeBank({ id: 'fin', bank_type: 'course_preset', preset_type: 'final' });
  const allBanks = [...chapterBanks, finalBank];

  // Case 1: Only 2/3 chapters summarized even if ch-3 exercise done -> locked
  const partialSummary: ChapterUnlockLike[] = [
    { chapter_index: 1, status: 'completed', has_summary: true },
    { chapter_index: 2, status: 'pending', has_summary: false },
    { chapter_index: 3, status: 'completed', has_summary: true },
  ];
  const lockedBySummary = getExamUnlockStatus(finalBank, allBanks, new Set(['ch-3']), partialSummary);
  assert.equal(lockedBySummary.isLocked, true);
  assert.match(lockedBySummary.lockReason ?? '', /tóm tắt đủ toàn bộ 3 chương/i);

  // Case 2: All 3 chapters summarized, but only ch-1 & ch-2 exercises completed (missing ch-3) -> locked
  const allSummarized: ChapterUnlockLike[] = [
    { chapter_index: 1, status: 'completed', has_summary: true },
    { chapter_index: 2, status: 'completed', has_summary: true },
    { chapter_index: 3, status: 'completed', has_summary: true },
  ];
  const lockedByLastChapter = getExamUnlockStatus(
    finalBank,
    allBanks,
    new Set(['ch-1', 'ch-2']),
    allSummarized,
  );
  assert.equal(lockedByLastChapter.isLocked, true);
  assert.match(lockedByLastChapter.lockReason ?? '', /Chương 3/i);

  // Case 3: All 3 chapters summarized AND final chapter (ch-3) exercise completed -> unlocked!
  const unlocked = getExamUnlockStatus(finalBank, allBanks, new Set(['ch-3']), allSummarized);
  assert.equal(unlocked.isLocked, false);
  assert.equal(unlocked.lockReason, null);
});

test('getCompletedBankIds counts submitted, grading, graded, and pending_regrade attempts', () => {
  const attempts: AttemptLike[] = [
    { bank_id: 'ch-1', status: 'in_progress' },
    { bank_id: 'ch-2', status: 'submitted' },
    { bank_id: 'ch-3', status: 'grading' },
    { question_bank_id: 'ch-4', status: 'graded' },
    { bank_id: 'ch-5', status: 'pending_regrade' },
  ];
  const ids = getCompletedBankIds(attempts);
  assert.equal(ids.has('ch-1'), false);
  assert.equal(ids.has('ch-2'), true);
  assert.equal(ids.has('ch-3'), true);
  assert.equal(ids.has('ch-4'), true);
  assert.equal(ids.has('ch-5'), true);
});

test('getSubmittedBankIds excludes in_progress and includes submitted, grading, graded, and pending_regrade', () => {
  const attempts: AttemptLike[] = [
    { bank_id: 'b-prog', status: 'in_progress', submitted_at: null },
    { bank_id: 'b-sub', status: 'submitted' },
    { bank_id: 'b-grad', status: 'grading' },
    { bank_id: 'b-done', status: 'graded' },
    { bank_id: 'b-pend', status: 'pending_regrade' },
    { question_bank_id: 'b-ts', status: 'unknown', submitted_at: '2026-12-15T10:00:00Z' },
  ];
  const ids = getSubmittedBankIds(attempts);
  assert.equal(ids.has('b-prog'), false);
  assert.equal(ids.has('b-sub'), true);
  assert.equal(ids.has('b-grad'), true);
  assert.equal(ids.has('b-done'), true);
  assert.equal(ids.has('b-pend'), true);
  assert.equal(ids.has('b-ts'), true);
});

test('buildBankAttemptSummaryMap summarizes graded bestScore10, latestGradedAttemptId, active, and failed attempts accurately', () => {
  const attempts: AttemptLike[] = [
    // Bank 1: 2 graded attempts (one on 20-pt scale = 15/20 -> 7.5/10, newer one 6/10)
    {
      id: 'att-1a',
      bank_id: 'bank-1',
      status: 'graded',
      total_score: 15,
      max_score: 20,
      graded_at: '2026-12-01T10:00:00Z',
    },
    {
      id: 'att-1b',
      bank_id: 'bank-1',
      status: 'graded',
      total_score: 6,
      max_score: 10,
      graded_at: '2026-12-02T10:00:00Z',
    },
    // Bank 2: submitted without total_score -> in_progress, cannot export with answers yet
    {
      id: 'att-2a',
      bank_id: 'bank-2',
      status: 'submitted',
      total_score: null,
      submitted_at: '2026-12-02T11:00:00Z',
    },
    // Bank 3: grading attempt -> in_progress + isGrading
    {
      id: 'att-3a',
      bank_id: 'bank-3',
      status: 'grading',
      started_at: '2026-12-02T12:00:00Z',
    },
    // Bank 4: failed attempt only -> not_started
    {
      id: 'att-4a',
      bank_id: 'bank-4',
      status: 'failed',
      started_at: '2026-12-02T12:00:00Z',
    },
    // Bank 5: has both graded and an in_progress retry -> graded + hasActiveAttempt
    {
      id: 'att-5a',
      bank_id: 'bank-5',
      status: 'graded',
      total_score: 8,
      max_score: 10,
      graded_at: '2026-12-01T08:00:00Z',
    },
    {
      id: 'att-5b',
      bank_id: 'bank-5',
      status: 'in_progress',
      started_at: '2026-12-03T08:00:00Z',
    },
  ];

  const map = buildBankAttemptSummaryMap(attempts);

  const b1 = map.get('bank-1') ?? EMPTY_BANK_ATTEMPT_SUMMARY;
  assert.equal(b1.state, 'graded');
  assert.equal(b1.canExportWithAnswers, true);
  assert.equal(b1.bestScore10, 7.5);
  assert.equal(b1.latestGradedAttemptId, 'att-1b');
  assert.equal(b1.hasActiveAttempt, false);
  assert.equal(b1.gradedCount, 2);

  const b2 = map.get('bank-2') ?? EMPTY_BANK_ATTEMPT_SUMMARY;
  assert.equal(b2.state, 'in_progress');
  assert.equal(b2.canExportWithAnswers, false);
  assert.equal(b2.hasActiveAttempt, true);
  assert.equal(b2.isGrading, false);

  const b3 = map.get('bank-3') ?? EMPTY_BANK_ATTEMPT_SUMMARY;
  assert.equal(b3.state, 'in_progress');
  assert.equal(b3.canExportWithAnswers, false);
  assert.equal(b3.isGrading, true);

  const b4 = map.get('bank-4') ?? EMPTY_BANK_ATTEMPT_SUMMARY;
  assert.equal(b4.state, 'not_started');
  assert.equal(b4.canExportWithAnswers, false);

  const b5 = map.get('bank-5') ?? EMPTY_BANK_ATTEMPT_SUMMARY;
  assert.equal(b5.state, 'graded');
  assert.equal(b5.canExportWithAnswers, true);
  assert.equal(b5.hasActiveAttempt, true);
  assert.equal(b5.latestGradedAttemptId, 'att-5a');

  assert.equal(map.get('missing-bank'), undefined);
});

test('PracticePage renders completion column, status filters, and click-to-review on graded bank title', () => {
  const practiceSrc = fs.readFileSync(
    path.resolve(process.cwd(), 'src/features/practice/PracticePage.vue'),
    'utf8',
  );
  assert.ok(practiceSrc.includes('buildBankAttemptSummaryMap'));
  assert.ok(practiceSrc.includes('usePracticeAttempts({ limit: 100 })'));
  assert.ok(practiceSrc.includes('Đã làm'));
  assert.ok(practiceSrc.includes('Đang làm'));
  assert.ok(practiceSrc.includes('Chưa làm'));
  assert.ok(practiceSrc.includes('statusFilterPills'));
  assert.ok(!practiceSrc.includes('Xem đáp án'));
  assert.ok(!practiceSrc.includes('bestScore10.toFixed'));
  assert.ok(practiceSrc.includes('title="Xem điểm và đáp án"'));
  assert.ok(practiceSrc.includes('latestGradedAttemptId}&from=practice'));
  assert.ok(practiceSrc.includes('useDeleteQuestionBank'));
  assert.ok(practiceSrc.includes('ConfirmDialog'));
  assert.ok(practiceSrc.includes('handleConfirmDeleteBank'));
  assert.ok(practiceSrc.includes('listCourseFilter'));
  assert.ok(practiceSrc.includes('courseFilteredBanks'));
  assert.ok(practiceSrc.includes('() => route.query.course_id'));
});
