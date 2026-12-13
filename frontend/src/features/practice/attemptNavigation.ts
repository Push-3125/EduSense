export interface AttemptBackDestination {
  to: string;
  label: string;
}

export interface AttemptBankBackContext {
  course_id?: string | null;
  chapter_id?: string | null;
  chapter_index?: number | null;
}

/**
 * Resolve contextual back destination & button label for PracticeAttemptPage:
 * - Honors the 4 whitelisted `?from=` origin values when present.
 * - Falls back to bank metadata (chapter detail -> course practice tab -> /practice).
 */
export function resolveAttemptBackDestination(
  fromParam: unknown,
  bank?: AttemptBankBackContext | null,
): AttemptBackDestination {
  const from = typeof fromParam === 'string' ? fromParam.trim() : '';

  if (from === 'exams') {
    return { to: '/exams', label: 'Quay lại Lịch thi' };
  }
  if (from === 'question-bank') {
    return { to: '/question-bank', label: 'Quay lại Ngân hàng câu hỏi' };
  }
  if (from === 'practice') {
    return { to: '/practice', label: 'Quay lại Luyện thi & Đề' };
  }
  if (from === 'course-practice' && bank?.course_id) {
    return { to: `/courses/${bank.course_id}?tab=practice`, label: 'Quay lại Bài tập môn học' };
  }

  if (bank?.course_id && bank?.chapter_id) {
    return {
      to: `/courses/${bank.course_id}/chapters/${bank.chapter_id}`,
      label:
        bank.chapter_index != null
          ? `Quay lại Chương ${bank.chapter_index}`
          : 'Quay lại trang chương',
    };
  }
  if (bank?.course_id) {
    return { to: `/courses/${bank.course_id}?tab=practice`, label: 'Quay lại Bài tập môn học' };
  }

  return { to: '/practice', label: 'Quay lại Luyện thi & Đề' };
}
