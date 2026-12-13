import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveAttemptBackDestination } from './attemptNavigation.ts';

test('resolveAttemptBackDestination honors the 4 whitelisted ?from= origins', () => {
  const bank = { course_id: 'course-1', chapter_id: 'ch-uuid-1', chapter_index: 1 };

  assert.deepEqual(resolveAttemptBackDestination('exams', bank), {
    to: '/exams',
    label: 'Quay lại Lịch thi',
  });
  assert.deepEqual(resolveAttemptBackDestination('question-bank', bank), {
    to: '/question-bank',
    label: 'Quay lại Ngân hàng câu hỏi',
  });
  assert.deepEqual(resolveAttemptBackDestination('practice', bank), {
    to: '/practice',
    label: 'Quay lại Luyện thi & Đề',
  });
  assert.deepEqual(resolveAttemptBackDestination('course-practice', bank), {
    to: '/courses/course-1?tab=practice',
    label: 'Quay lại Bài tập môn học',
  });
});

test('resolveAttemptBackDestination ignores invalid ?from= and falls back to bank metadata', () => {
  assert.deepEqual(
    resolveAttemptBackDestination('https://evil.example', {
      course_id: 'course-1',
      chapter_id: 'ch-uuid-1',
      chapter_index: 1,
    }),
    {
      to: '/courses/course-1/chapters/ch-uuid-1',
      label: 'Quay lại Chương 1',
    },
  );
  assert.deepEqual(
    resolveAttemptBackDestination(null, {
      course_id: 'course-1',
      chapter_id: 'ch-uuid-5',
      chapter_index: 5,
    }),
    {
      to: '/courses/course-1/chapters/ch-uuid-5',
      label: 'Quay lại Chương 5',
    },
  );
  assert.deepEqual(
    resolveAttemptBackDestination(undefined, {
      course_id: 'course-1',
      chapter_id: null,
      chapter_index: 1,
    }),
    {
      to: '/courses/course-1?tab=practice',
      label: 'Quay lại Bài tập môn học',
    },
  );
  assert.deepEqual(resolveAttemptBackDestination(undefined, null), {
    to: '/practice',
    label: 'Quay lại Luyện thi & Đề',
  });
});
