import type { PracticeQuestionBankDTO } from '../../types';

export interface ExamUnlockStatus {
  isLocked: boolean;
  completedCount: number;
  requiredCount: number;
  totalChapters: number;
  lockReason: string | null;
}

export interface AttemptLike {
  id?: string | null;
  bank_id?: string | null;
  question_bank_id?: string | null;
  status?: string | null;
  total_score?: number | null;
  max_score?: number | null;
  started_at?: string | null;
  submitted_at?: string | null;
  graded_at?: string | null;
}

export type BankCompletionState = 'graded' | 'in_progress' | 'not_started';

export interface BankAttemptSummary {
  state: BankCompletionState;
  canExportWithAnswers: boolean;
  hasActiveAttempt: boolean;
  isGrading: boolean;
  bestScore10: number | null;
  latestGradedAttemptId: string | null;
  gradedCount: number;
}

export const EMPTY_BANK_ATTEMPT_SUMMARY: BankAttemptSummary = {
  state: 'not_started',
  canExportWithAnswers: false,
  hasActiveAttempt: false,
  isGrading: false,
  bestScore10: null,
  latestGradedAttemptId: null,
  gradedCount: 0,
};

function parseTimestampMs(iso?: string | null): number {
  if (!iso) return 0;
  const ms = new Date(iso).getTime();
  return Number.isFinite(ms) ? ms : 0;
}

export function buildBankAttemptSummaryMap(
  attempts: AttemptLike[] | undefined | null,
): Map<string, BankAttemptSummary> {
  const grouped = new Map<string, AttemptLike[]>();
  if (Array.isArray(attempts)) {
    for (const attempt of attempts) {
      const bankId = attempt?.bank_id ?? attempt?.question_bank_id;
      if (!bankId) continue;
      const list = grouped.get(bankId) ?? [];
      list.push(attempt);
      grouped.set(bankId, list);
    }
  }

  const summaries = new Map<string, BankAttemptSummary>();
  for (const [bankId, list] of grouped.entries()) {
    const gradedAttempts = list.filter(
      (a) =>
        (a.status === 'graded' || a.status === 'submitted') &&
        a.total_score != null,
    );
    const activeAttempts = list.filter(
      (a) =>
        a.status === 'in_progress' ||
        a.status === 'grading' ||
        a.status === 'pending_regrade' ||
        (a.status === 'submitted' && a.total_score == null),
    );
    const isGrading = list.some(
      (a) => a.status === 'grading' || a.status === 'pending_regrade',
    );
    const hasActiveInProgressOrGrading = list.some(
      (a) => a.status === 'in_progress' || a.status === 'grading',
    );

    if (gradedAttempts.length > 0) {
      let bestScore10: number | null = null;
      let latestAttempt: AttemptLike | null = null;
      let latestTime = -1;

      for (const a of gradedAttempts) {
        const score = Number(a.total_score);
        if (Number.isFinite(score)) {
          const max = a.max_score != null ? Number(a.max_score) : 10;
          const normalized = max > 0 ? (score / max) * 10 : score;
          if (bestScore10 === null || normalized > bestScore10) {
            bestScore10 = normalized;
          }
        }
        const ts = parseTimestampMs(a.graded_at ?? a.submitted_at ?? a.started_at);
        if (latestAttempt === null || ts >= latestTime) {
          latestAttempt = a;
          latestTime = ts;
        }
      }

      summaries.set(bankId, {
        state: 'graded',
        canExportWithAnswers: true,
        hasActiveAttempt: hasActiveInProgressOrGrading,
        isGrading,
        bestScore10,
        latestGradedAttemptId: latestAttempt?.id ?? null,
        gradedCount: gradedAttempts.length,
      });
      continue;
    }

    if (activeAttempts.length > 0) {
      summaries.set(bankId, {
        state: 'in_progress',
        canExportWithAnswers: false,
        hasActiveAttempt: true,
        isGrading,
        bestScore10: null,
        latestGradedAttemptId: null,
        gradedCount: 0,
      });
      continue;
    }

    summaries.set(bankId, { ...EMPTY_BANK_ATTEMPT_SUMMARY });
  }

  return summaries;
}

export interface ChapterUnlockLike {
  id?: string;
  chapter_index: number;
  status?: string | null;
  has_summary?: boolean;
}

// Audit #46: include pending_regrade as a completed submission for unlock checks
const COMPLETED_ATTEMPT_STATUSES = new Set([
  'submitted',
  'grading',
  'graded',
  'pending_regrade',
]);

export function getCompletedBankIds(
  attempts: AttemptLike[] | undefined | null,
): Set<string> {
  const ids = new Set<string>();
  if (!Array.isArray(attempts)) return ids;
  for (const attempt of attempts) {
    const bId = attempt?.bank_id ?? attempt?.question_bank_id;
    if (bId && attempt?.status && COMPLETED_ATTEMPT_STATUSES.has(attempt.status)) {
      ids.add(bId);
    }
  }
  return ids;
}

export function getSubmittedBankIds(
  attempts: AttemptLike[] | undefined | null,
): Set<string> {
  const ids = new Set<string>();
  if (!Array.isArray(attempts)) return ids;
  for (const attempt of attempts) {
    const bId = attempt?.bank_id ?? attempt?.question_bank_id;
    if (!bId) continue;
    const isSubmittedStatus = Boolean(
      attempt?.status && COMPLETED_ATTEMPT_STATUSES.has(attempt.status),
    );
    const hasSubmittedTimestamp = Boolean(attempt?.submitted_at);
    if (isSubmittedStatus || hasSubmittedTimestamp) {
      ids.add(bId);
    }
  }
  return ids;
}

function isChapterSummarized(ch: ChapterUnlockLike): boolean {
  if (ch.has_summary === true) return true;
  return ch.status === 'completed' || ch.status === 'ready';
}

export function getExamUnlockStatus(
  bank: PracticeQuestionBankDTO,
  allBanks: PracticeQuestionBankDTO[],
  completedBankIds: Set<string>,
  chapters?: ChapterUnlockLike[],
): ExamUnlockStatus {
  // QĐ #1 & BS-06: Midterm ("Bài ôn tập") and custom banks are ALWAYS unlocked
  const isFinal = bank.preset_type === 'final' && bank.bank_type !== 'consolidated';

  if (!bank.course_id || !isFinal) {
    return {
      isLocked: false,
      completedCount: 0,
      requiredCount: 0,
      totalChapters: 0,
      lockReason: null,
    };
  }

  const chapterBanks = allBanks.filter(
    (b) =>
      b.course_id === bank.course_id &&
      (b.preset_type === 'chapter_review' || b.bank_type === 'chapter'),
  );

  // QĐ #1 (full check when course chapters metadata is available):
  // 1) 100% of chapters must be summarized (completed/ready/has_summary)
  // 2) At least one chapter exercise for the final chapter (max chapter_index) must be completed
  if (Array.isArray(chapters) && chapters.length > 0) {
    const totalChapters = chapters.length;
    const summarizedCount = chapters.filter(isChapterSummarized).length;

    if (summarizedCount < totalChapters) {
      return {
        isLocked: true,
        completedCount: summarizedCount,
        requiredCount: totalChapters,
        totalChapters,
        lockReason: `Cần tóm tắt đủ toàn bộ ${totalChapters} chương để mở Bài tập tổng kết (đã tóm tắt ${summarizedCount}/${totalChapters})`,
      };
    }

    const lastChapterIndex = Math.max(...chapters.map((c) => c.chapter_index));
    const finalChapterBanks = chapterBanks.filter(
      (b) => b.chapter_index === lastChapterIndex,
    );
    const hasCompletedLastChapter = finalChapterBanks.some((b) =>
      completedBankIds.has(b.id),
    );

    if (!hasCompletedLastChapter) {
      return {
        isLocked: true,
        completedCount: 0,
        requiredCount: 1,
        totalChapters,
        lockReason: `Cần hoàn thành bài tập Chương ${lastChapterIndex} (chương cuối cùng) để mở Bài tập tổng kết`,
      };
    }

    return {
      isLocked: false,
      completedCount: totalChapters,
      requiredCount: totalChapters,
      totalChapters,
      lockReason: null,
    };
  }

  // Fallback for 3-arg callers without chapter metadata: check final chapter bank group
  if (chapterBanks.length === 0) {
    return {
      isLocked: false,
      completedCount: 0,
      requiredCount: 0,
      totalChapters: 0,
      lockReason: null,
    };
  }

  const indexedBanks = chapterBanks.filter((b) => b.chapter_index != null);
  if (indexedBanks.length > 0) {
    const lastChapterIndex = Math.max(
      ...indexedBanks.map((b) => b.chapter_index as number),
    );
    const finalChapterBanks = indexedBanks.filter(
      (b) => b.chapter_index === lastChapterIndex,
    );
    const hasCompletedLastChapter = finalChapterBanks.some((b) =>
      completedBankIds.has(b.id),
    );
    const uniqueIndices = new Set(indexedBanks.map((b) => b.chapter_index));
    return {
      isLocked: !hasCompletedLastChapter,
      completedCount: hasCompletedLastChapter ? uniqueIndices.size : 0,
      requiredCount: uniqueIndices.size,
      totalChapters: uniqueIndices.size,
      lockReason: hasCompletedLastChapter
        ? null
        : `Cần hoàn thành bài tập Chương ${lastChapterIndex} (chương cuối cùng) để mở Bài tập tổng kết`,
    };
  }

  const anyCompleted = chapterBanks.some((b) => completedBankIds.has(b.id));
  return {
    isLocked: !anyCompleted,
    completedCount: anyCompleted ? 1 : 0,
    requiredCount: 1,
    totalChapters: 1,
    lockReason: anyCompleted
      ? null
      : 'Cần hoàn thành bài tập chương cuối cùng để mở Bài tập tổng kết',
  };
}
