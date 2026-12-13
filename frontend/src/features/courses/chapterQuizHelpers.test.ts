import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  buildChapterBankVersionMap,
  formatChapterBankDisplayTitle,
  getChapterExerciseButtonState,
  sanitizeQuestionCount,
  selectLatestChapterBanks,
} from './chapterQuizHelpers';

function readSrc(relPath: string): string {
  return fs.readFileSync(path.resolve(process.cwd(), 'src', relPath), 'utf8');
}

describe('T-M04 ChapterDetailPage 4-state exercise button lifecycle (BS-10, YC 11, Audit #30)', () => {
  it('State 1 (hidden): hides button when summary is missing, pending, or generating', () => {
    assert.equal(
      getChapterExerciseButtonState({
        hasDetailedSummary: false,
        chapterStatus: 'pending',
        chapterBanks: [],
        attempts: [],
      }).mode,
      'hidden',
    );
    assert.equal(
      getChapterExerciseButtonState({
        hasDetailedSummary: true,
        chapterStatus: 'generating',
        chapterBanks: [],
        attempts: [],
      }).mode,
      'hidden',
    );
    assert.equal(
      getChapterExerciseButtonState({
        hasDetailedSummary: true,
        chapterStatus: 'completed',
        isSummarizing: true,
        chapterBanks: [{ id: 'bank-1' }],
        attempts: [],
      }).mode,
      'hidden',
    );
  });

  it('State 2 (create_first): shows Tạo bài tập when summarized with 0 banks', () => {
    const state = getChapterExerciseButtonState({
      hasDetailedSummary: true,
      chapterStatus: 'completed',
      chapterBanks: [],
      attempts: [],
    });
    assert.equal(state.mode, 'create_first');
    assert.equal(state.label, 'Tạo bài tập');
    assert.equal(state.targetBankId, null);
  });

  it('State 3 (start_now): shows Làm bài ngay when latest bank has 0 attempts', () => {
    const state = getChapterExerciseButtonState({
      hasDetailedSummary: true,
      chapterStatus: 'completed',
      chapterBanks: [
        { id: 'bank-old', created_at: '2026-11-29T01:00:00Z' },
        { id: 'bank-new', created_at: '2026-11-30T01:00:00Z' },
      ],
      attempts: [{ id: 'att-old', bank_id: 'bank-old', status: 'graded' }],
    });
    assert.equal(state.mode, 'start_now');
    assert.equal(state.label, 'Làm bài ngay');
    assert.equal(state.targetBankId, 'bank-new');
    assert.equal(state.existingBanksCount, 2);
  });

  it('State 4 (create_new): transitions to Tạo bài tập mới once latest bank has an attempt and exposes active resumeAttemptId', () => {
    const gradedState = getChapterExerciseButtonState({
      hasDetailedSummary: true,
      chapterStatus: 'completed',
      chapterBanks: [{ id: 'bank-1', created_at: '2026-11-30T01:00:00Z' }],
      attempts: [{ id: 'att-1', bank_id: 'bank-1', status: 'graded' }],
    });
    assert.equal(gradedState.mode, 'create_new');
    assert.equal(gradedState.label, 'Tạo bài tập mới');
    assert.equal(gradedState.resumeAttemptId, null);

    const activeState = getChapterExerciseButtonState({
      hasDetailedSummary: true,
      chapterStatus: 'completed',
      chapterBanks: [{ id: 'bank-1', created_at: '2026-11-30T01:00:00Z' }],
      attempts: [{ id: 'att-active', bank_id: 'bank-1', status: 'in_progress' }],
    });
    assert.equal(activeState.mode, 'create_new');
    assert.equal(activeState.label, 'Tạo bài tập mới');
    assert.equal(activeState.resumeAttemptId, 'att-active');
  });

  it('sanitizes decimal, negative, NaN, and over-limit question counts safely', () => {
    assert.equal(sanitizeQuestionCount(5.8, 30), 5);
    assert.equal(sanitizeQuestionCount(-3, 30), 0);
    assert.equal(sanitizeQuestionCount(Number.NaN, 30), 0);
    assert.equal(sanitizeQuestionCount(45, 30), 30);
  });

  it('assigns concise sequential chapter versions for both legacy and versioned banks', () => {
    const banks = [
      {
        id: 'b1',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: '[Môn A] Chương 1: Đề cũ 1',
        created_at: '2026-11-29T01:00:00Z',
      },
      {
        id: 'b2',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: '[Môn A] Chương 1: Đề cũ 2',
        created_at: '2026-11-29T02:00:00Z',
      },
      {
        id: 'b3',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Chương 1: Phiên bản 3',
        created_at: '2026-11-30T01:00:00Z',
      },
    ];
    const vMap = buildChapterBankVersionMap(banks);
    assert.equal(formatChapterBankDisplayTitle(banks[0], vMap), 'Chương 1: Phiên bản 1');
    assert.equal(formatChapterBankDisplayTitle(banks[1], vMap), 'Chương 1: Phiên bản 2');
    assert.equal(formatChapterBankDisplayTitle(banks[2], vMap), 'Chương 1: Phiên bản 3');
  });

  it('selectLatestChapterBanks keeps only the latest version per chapter sorted ascending', () => {
    const banks = [
      {
        id: 'ch3-v1',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 3,
        name: 'Chương 3: Phiên bản 1',
        created_at: '2026-11-29T01:00:00Z',
      },
      {
        id: 'ch1-v1',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Chương 1: Phiên bản 1',
        created_at: '2026-11-28T01:00:00Z',
      },
      {
        id: 'ch1-v3',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Chương 1: Phiên bản 3',
        created_at: '2026-11-30T01:00:00Z',
      },
      {
        id: 'ch1-v2',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Chương 1: Phiên bản 2',
        created_at: '2026-11-29T01:00:00Z',
      },
      {
        id: 'ch2-v1',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 2,
        name: 'Chương 2: Phiên bản 1',
        created_at: '2026-11-29T02:00:00Z',
      },
      {
        id: 'ch3-v2',
        course_id: 'c1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 3,
        name: 'Chương 3: Phiên bản 2',
        created_at: '2026-11-30T02:00:00Z',
      },
      {
        id: 'final-1',
        course_id: 'c1',
        bank_type: 'final',
        preset_type: 'final',
        chapter_index: null,
        name: 'Tổng kết',
        created_at: '2026-11-30T03:00:00Z',
      },
    ];
    const vMap = buildChapterBankVersionMap(banks);
    const latest = selectLatestChapterBanks(banks, vMap);
    assert.deepEqual(
      latest.map((b) => b.id),
      ['ch1-v3', 'ch2-v1', 'ch3-v2'],
    );
    assert.equal(formatChapterBankDisplayTitle(latest[0], vMap), 'Chương 1: Phiên bản 3');
  });

  it('selectLatestChapterBanks breaks version ties by newest created_at and handles empty or unindexed banks', () => {
    assert.deepEqual(selectLatestChapterBanks([]), []);

    const tieBanks = [
      {
        id: 'b-older',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Ôn chương 1 cũ',
        created_at: '2026-11-28T01:00:00Z',
      },
      {
        id: 'b-newer',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Ôn chương 1 mới',
        created_at: '2026-11-29T01:00:00Z',
      },
      {
        id: 'b-unindexed',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: null,
        name: 'Ôn tập chương tổng hợp',
        created_at: '2026-11-27T01:00:00Z',
      },
    ];
    const latestTie = selectLatestChapterBanks(tieBanks);
    assert.deepEqual(
      latestTie.map((b) => b.id),
      ['b-newer', 'b-unindexed'],
    );

    const singleVersion = [
      {
        id: 'only-1',
        bank_type: 'chapter',
        preset_type: 'chapter_review',
        chapter_index: 1,
        name: 'Chương 1: Phiên bản 1',
        created_at: '2026-11-28T01:00:00Z',
      },
    ];
    assert.deepEqual(
      selectLatestChapterBanks(singleVersion).map((b) => b.id),
      ['only-1'],
    );
  });

  it('CourseDetailPage uses selectLatestChapterBanks and links older versions to /practice', () => {
    const courseDetail = readSrc('features/courses/CourseDetailPage.vue');
    assert.ok(courseDetail.includes('selectLatestChapterBanks'));
    assert.ok(courseDetail.includes('/practice?course_id='));
    assert.ok(courseDetail.includes('olderCount'));
  });

  it('verifies BS-04 (no Bổ sung CLO link) and ChapterQuizConfigModal integration on ChapterDetailPage', () => {
    const chapterPage = readSrc('features/courses/ChapterDetailPage.vue');
    assert.ok(chapterPage.includes('getChapterExerciseButtonState'));
    assert.ok(chapterPage.includes('ChapterQuizConfigModal'));
    assert.ok(!chapterPage.includes('Bổ sung CLO'), 'BS-04: must not render Bổ sung CLO link');
    assert.ok(!chapterPage.includes('Thêm CLO'), 'BS-04: must not render Thêm CLO link');
    assert.ok(!chapterPage.includes('Đã tạo xong:'), 'Must not render redundant green newlyCreatedBank banner');
    assert.ok(!chapterPage.includes('Tiếp tục làm bài'), 'Must not render Tiếp tục làm bài next to Tạo bài tập mới');
  });
});

describe('T-M05 DocumentsPage read-only management compliance (BS-09)', () => {
  it('removes upload dropzone, role upload selector, upload modal, and upload queue tray while preserving management controls', () => {
    const docsPage = readSrc('features/documents/DocumentsPage.vue');
    assert.ok(!docsPage.includes('DropzoneArea'), 'BS-09: must remove DropzoneArea from DocumentsPage');
    assert.ok(!docsPage.includes('UploadQueueTray'), 'BS-09: must remove UploadQueueTray from DocumentsPage');
    assert.ok(!docsPage.includes('useUploadQueue'), 'BS-09: must remove useUploadQueue from DocumentsPage');
    assert.ok(!docsPage.includes('openUploadModal'), 'BS-09: must remove upload modal trigger from DocumentsPage');
    assert.ok(!docsPage.includes('Tải tài liệu mới lên'), 'BS-09: must remove Tải tài liệu mới lên button');
    assert.ok(docsPage.includes('Vào khóa học'), 'BS-09: must preserve Vào khóa học navigation link');
    assert.ok(docsPage.includes('DocumentItemCard'), 'BS-09: must preserve DocumentItemCard management list');
  });
});
