<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  Plus,
  MapPin,
  Clock,
  Calendar,
  GraduationCap,
  AlertCircle,
  BookOpen,
  Play,
  Lock,
  Trash2,
} from 'lucide-vue-next';
import Card from '../../components/ui/Card.vue';
import Button from '../../components/ui/Button.vue';
import Badge from '../../components/ui/Badge.vue';
import Input from '../../components/ui/Input.vue';
import Modal from '../../components/ui/Modal.vue';
import Skeleton from '../../components/ui/Skeleton.vue';
import { useUIStore } from '../../stores/ui';
import type { ExamData, ExamScheduleType } from '../../types/exams';
import type { PracticeQuestionBankDTO } from '../../types';
import { useExams, useExamCourses, useCreateExam, useDeleteExam } from './composables';
import {
  useQuestionBanks,
  usePracticeAttempts,
  useStartAttempt,
} from '../practice/composables';
import {
  getCompletedBankIds,
  getExamUnlockStatus,
  getSubmittedBankIds,
} from '../practice/examUnlockUtils';
import { addDays, toLocalDateKey } from '../calendar/calendarUtils';

function formatShortExamNote(note: string): string {
  return note
    .replace(/^Đề thi (?:Giữa|Cuối) kỳ theo barem hệ thống\s*/i, '')
    .replace(/^\(([^)]+)\)\s*[—-]\s*Phạm vi:\s*/i, '$1 • ')
    .replace(/\.?\s*Làm bài tại mục Luyện tập\s*->\s*(?:Giữa|Cuối) kỳ\.?$/i, '')
    .trim();
}

const router = useRouter();
const uiStore = useUIStore();

const selectedCourseId = ref<string>('all');
const upcomingOnly = ref<boolean>(false);
const startingExamId = ref<string | null>(null);

const getDefaultManualDateTime = () => {
  const tomorrow = addDays(new Date(), 1);
  return `${toLocalDateKey(tomorrow)}T08:30`;
};

// Modal state for Add / Delete
const isFormOpen = ref(false);
const formScheduleType = ref<ExamScheduleType>('study');
const formCourseId = ref('');
const formTitle = ref('');
const formExamAt = ref(getDefaultManualDateTime());
const formNotes = ref('');
const deleteTarget = ref<ExamData | null>(null);

const queryParams = computed(() => ({
  course_id: selectedCourseId.value !== 'all' ? selectedCourseId.value : undefined,
  upcoming_only: upcomingOnly.value ? true : undefined,
  skip: 0,
  limit: 50,
}));

const { data: examsData, isLoading, isError, refetch } = useExams(queryParams);
const { data: coursesData } = useExamCourses();
const { data: banksData } = useQuestionBanks({ limit: 100 });
const { data: attemptsData } = usePracticeAttempts({ limit: 100 });

const createMutation = useCreateExam();
const deleteMutation = useDeleteExam();
const startAttemptMutation = useStartAttempt();

const exams = computed(() => examsData.value?.items || []);
const courses = computed(() => coursesData.value?.items || []);
const banks = computed(() =>
  (banksData.value?.data || []).filter((b) => {
    const isActive = !b.status || b.status.toUpperCase() === 'ACTIVE';
    const qCount = b.question_count ?? b.questions?.length ?? 0;
    return isActive && qCount > 0;
  })
);
const completedBankIds = computed(() =>
  getCompletedBankIds(attemptsData.value?.data || [])
);
const submittedBankIds = computed(() =>
  getSubmittedBankIds(attemptsData.value?.data || [])
);

const getCourseLabel = (courseId: string) => {
  const course = courses.value.find((c) => c.id === courseId);
  if (!course) return 'Học phần chung';
  return course.course_code ? `${course.course_code} • ${course.name}` : course.name;
};

const findMatchedBank = (exam: ExamData): PracticeQuestionBankDTO | undefined => {
  const lowerTitle = exam.title.toLowerCase();
  const targetPreset = lowerTitle.includes('giữa kỳ')
    ? 'midterm'
    : lowerTitle.includes('cuối kỳ')
      ? 'final'
      : null;
  if (!targetPreset) return undefined;
  return banks.value.find(
    (b) =>
      b.course_id === exam.course_id &&
      b.preset_type === targetPreset &&
      b.bank_type !== 'consolidated'
  );
};

const examCards = computed(() =>
  exams.value
    .filter((exam) => {
      if (exam.is_manual_schedule) return true;
      const matchedBank = findMatchedBank(exam);
      // Ẩn lịch thi hệ thống khỏi trang /exams sau khi đã nộp bài (giữ nguyên DB cho Thời khóa biểu)
      return !(matchedBank && submittedBankIds.value.has(matchedBank.id));
    })
    .map((exam) => {
      const isManual = Boolean(exam.is_manual_schedule);
      const matchedBank = isManual ? undefined : findMatchedBank(exam);
      const unlock = matchedBank
        ? getExamUnlockStatus(matchedBank, banks.value, completedBankIds.value)
        : null;
      const examMs = new Date(exam.exam_at).getTime();
      const isUrgent = !Number.isNaN(examMs) && (examMs - Date.now()) / (1000 * 60 * 60 * 24) <= 5;
      return {
        exam,
        isManual,
        unlock,
        isUrgent,
        isStarting: startingExamId.value === exam.id,
        formattedExamAt: new Date(exam.exam_at).toLocaleString('vi-VN', {
          day: '2-digit',
          month: '2-digit',
          year: 'numeric',
          hour: '2-digit',
          minute: '2-digit',
        }),
      };
    })
);

const openDeleteConfirm = (exam: ExamData) => {
  if (!exam.is_manual_schedule) return;
  deleteTarget.value = exam;
};

const handleConfirmDelete = () => {
  const target = deleteTarget.value;
  if (!target || deleteMutation.isPending.value) return;
  deleteMutation.mutate(target.id, {
    onSuccess: () => {
      deleteTarget.value = null;
      uiStore.addToast({
        title: 'Đã xóa lịch',
        description: `Lịch "${target.title}" đã được xóa.`,
        variant: 'success',
      });
    },
    onError: () => {
      uiStore.addToast({
        title: 'Không thể xóa lịch',
        description: 'Vui lòng thử lại sau.',
        variant: 'error',
      });
    },
  });
};

const handleOpenExam = async (exam: ExamData) => {
  if (exam.is_manual_schedule) {
    const examDate = new Date(exam.exam_at);
    const target = Number.isNaN(examDate.getTime())
      ? '/calendar'
      : `/calendar?date=${toLocalDateKey(examDate)}`;
    router.push(target);
    return;
  }

  if (startingExamId.value) return;
  const matchedBank = findMatchedBank(exam);
  if (!matchedBank) {
    router.push(`/practice?course_id=${exam.course_id}`);
    return;
  }

  const unlock = getExamUnlockStatus(
    matchedBank,
    banks.value,
    completedBankIds.value
  );
  if (unlock.isLocked) {
    uiStore.addToast({
      title: 'Đề thi đang bị khóa',
      description:
        unlock.lockReason ||
        'Bạn cần hoàn thành đủ bài tập chương trước khi làm bài thi này.',
      variant: 'warning',
    });
    return;
  }

  startingExamId.value = exam.id;
  try {
    const res = await startAttemptMutation.mutateAsync(matchedBank.id);
    router.push(`/practice/${matchedBank.id}/attempt?attempt_id=${res.attempt_id}&from=exams`);
  } catch (err) {
    uiStore.addToast({
      title: 'Không thể bắt đầu bài thi',
      description: err instanceof Error ? err.message : 'Vui lòng thử lại sau.',
      variant: 'error',
    });
  } finally {
    startingExamId.value = null;
  }
};

const openCreateModal = () => {
  formScheduleType.value = 'study';
  formCourseId.value = courses.value[0]?.id || '';
  formTitle.value = '';
  formExamAt.value = getDefaultManualDateTime();
  formNotes.value = '';
  isFormOpen.value = true;
};

const handleSubmitExam = () => {
  if (!formTitle.value.trim() || !formExamAt.value) return;

  const parsedExamAt = new Date(formExamAt.value);
  if (Number.isNaN(parsedExamAt.getTime())) {
    uiStore.addToast({
      title: 'Ngày & giờ không hợp lệ',
      description: 'Vui lòng nhập đầy đủ ngày, tháng, năm và giờ.',
      variant: 'warning',
    });
    return;
  }

  const examIso = parsedExamAt.toISOString();
  const targetCourseId = formCourseId.value || courses.value[0]?.id;
  if (!targetCourseId) {
    uiStore.addToast({
      title: 'Chưa có môn học',
      description: 'Vui lòng tạo ít nhất một môn học trước khi thêm lịch mới.',
      variant: 'warning',
    });
    return;
  }

  createMutation.mutate(
    {
      course_id: targetCourseId,
      title: formTitle.value.trim(),
      exam_at: examIso,
      duration_minutes: null,
      location: null,
      notes: formNotes.value.trim() || null,
      schedule_type: formScheduleType.value,
    },
    {
      onSuccess: (created) => {
        isFormOpen.value = false;
        uiStore.addToast({
          title: 'Đã thêm lịch mới',
          description: `Lịch "${created.title}" đã được đồng bộ vào thời khóa biểu.`,
          variant: 'success',
        });
      },
      onError: () => {
        uiStore.addToast({
          title: 'Không thể thêm lịch mới',
          description: 'Vui lòng kiểm tra thông tin và thử lại.',
          variant: 'error',
        });
      },
    }
  );
};
</script>

<template>
  <div class="space-y-6">
    <!-- Header -->
    <div
      class="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 bg-surface p-6 rounded-2xl border border-border shadow-[var(--elevation-card)]"
    >
      <div>
        <h1 class="text-xl sm:text-2xl font-extrabold text-text-primary tracking-tight">
          Lịch kiểm tra &amp; Đánh giá
        </h1>
        <p class="text-xs sm:text-sm text-text-secondary mt-1">
          Lịch bài kiểm tra đánh giá và ghi chú chuẩn bị cho từng khóa học.
        </p>
      </div>

      <Button variant="primary" size="sm" @click="openCreateModal">
        <template #leftIcon>
          <Plus class="w-4 h-4" />
        </template>
        Thêm lịch mới
      </Button>
    </div>

    <!-- Filters -->
    <div
      class="flex flex-wrap items-center justify-between gap-3 bg-surface p-4 rounded-xl border border-border shadow-[var(--elevation-card)]"
    >
      <div class="flex flex-wrap items-center gap-3">
        <select
          v-model="selectedCourseId"
          aria-label="Lọc lịch thi theo môn học"
          class="px-3 py-2 rounded-xl border border-outline bg-surface-container-low text-xs font-medium text-text-primary focus:outline-none focus:ring-2 focus:ring-primary"
        >
          <option value="all" class="bg-surface text-text-primary">Tất cả môn học</option>
          <option v-for="c in courses" :key="c.id" :value="c.id" class="bg-surface text-text-primary">
            {{ c.course_code ? `${c.course_code} - ${c.name}` : c.name }}
          </option>
        </select>

        <label
          class="inline-flex items-center gap-2 text-xs font-medium text-text-primary cursor-pointer select-none"
        >
          <input
            v-model="upcomingOnly"
            type="checkbox"
            class="rounded border-outline accent-primary focus:ring-primary"
          />
          <span>Chỉ hiện lịch sắp tới</span>
        </label>
      </div>

      <span class="text-xs font-mono text-text-secondary">
        Tổng số: <strong class="text-text-primary">{{ examCards.length }}</strong> lịch
      </span>
    </div>

    <!-- State 1: Loading -->
    <div v-if="isLoading" class="grid grid-cols-1 md:grid-cols-2 gap-6">
      <Card v-for="n in 2" :key="n" class="p-6 space-y-4">
        <div class="flex justify-between">
          <Skeleton class-name="h-5 w-28" />
          <Skeleton class-name="h-5 w-20" />
        </div>
        <Skeleton class-name="h-6 w-3/4" />
        <Skeleton class-name="h-20 w-full rounded-xl" />
      </Card>
    </div>

    <!-- State 2: Error -->
    <Card
      v-if="isError && !isLoading"
      class="p-8 text-center space-y-3 border-error-border bg-error-container/30"
    >
      <AlertCircle class="w-10 h-10 text-error mx-auto" />
      <h2 class="text-base font-bold text-text-primary">Không thể tải danh sách lịch</h2>
      <p class="text-xs text-text-secondary">
        Đã xảy ra lỗi khi tải danh sách lịch. Vui lòng thử lại.
      </p>
      <div>
        <Button variant="primary" size="sm" @click="refetch()">
          Thử tải lại
        </Button>
      </div>
    </Card>

    <!-- State 3: Empty -->
    <Card
      v-if="!isLoading && !isError && examCards.length === 0"
      class="p-10 text-center space-y-3"
    >
      <GraduationCap class="w-10 h-10 text-primary-text mx-auto" :stroke-width="2" />
      <h2 class="text-base font-bold text-text-primary">
        Chưa có lịch nào
      </h2>
      <p class="text-xs text-text-secondary max-w-md mx-auto">
        Hãy thêm lịch tự ôn tập hoặc lịch thi để hệ thống nhắc nhở và đồng bộ với thời khóa biểu.
      </p>
      <div class="pt-1">
        <Button variant="primary" size="sm" @click="openCreateModal">
          <template #leftIcon>
            <Plus class="w-4 h-4" />
          </template>
          Thêm lịch mới
        </Button>
      </div>
    </Card>

    <!-- State 4: Data Grid -->
    <div
      v-if="!isLoading && !isError && examCards.length > 0"
      class="grid grid-cols-1 md:grid-cols-2 gap-6"
    >
      <Card
        v-for="item in examCards"
        :key="item.exam.id"
        hoverable
        role="button"
        tabindex="0"
        class="group space-y-4 flex flex-col justify-between cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        @click="handleOpenExam(item.exam)"
        @keydown.enter.prevent="handleOpenExam(item.exam)"
        @keydown.space.prevent="handleOpenExam(item.exam)"
      >
        <div class="space-y-3">
          <div class="flex items-start justify-between gap-2">
            <div class="flex flex-wrap items-center gap-2">
              <Badge :variant="item.isManual ? 'lavender' : 'primary'">
                {{ item.isManual ? 'Người dùng' : 'Hệ thống' }}
              </Badge>
              <Badge
                v-if="item.isManual"
                :variant="(item.exam.schedule_type ?? 'exam') === 'study' ? 'neutral' : 'danger'"
              >
                {{ (item.exam.schedule_type ?? 'exam') === 'study' ? 'Tự ôn tập' : 'Lịch thi' }}
              </Badge>
              <span
                class="inline-flex items-center gap-1 text-xs font-semibold text-on-primary-container bg-primary-container border border-primary-border px-2.5 py-0.5 rounded-lg"
              >
                <BookOpen class="w-3.5 h-3.5 shrink-0" />
                <span>{{ getCourseLabel(item.exam.course_id) }}</span>
              </span>
            </div>

            <template v-if="item.isManual">
              <button
                type="button"
                class="inline-flex items-center gap-1 text-xs font-semibold text-error bg-error-container/50 hover:bg-error-container border border-error-border px-2.5 py-1 rounded-lg shrink-0 transition-colors cursor-pointer"
                aria-label="Xóa lịch của bạn"
                @click.stop="openDeleteConfirm(item.exam)"
                @keydown.enter.stop
                @keydown.space.stop
              >
                <Trash2 class="w-3.5 h-3.5 shrink-0" :stroke-width="2.2" />
                <span>Xóa</span>
              </button>
            </template>
            <template v-else>
              <span
                v-if="item.unlock?.isLocked"
                :title="item.unlock.lockReason || undefined"
                class="inline-flex items-center gap-1.5 text-xs font-semibold text-text-secondary bg-surface-container border border-border px-3 py-1 rounded-lg shrink-0"
              >
                <Lock class="w-3.5 h-3.5 shrink-0" :stroke-width="2.2" />
                <span>Đã khóa</span>
              </span>
              <span
                v-else
                class="inline-flex items-center gap-1.5 text-xs font-bold text-on-primary-container bg-primary-container border border-primary-border group-hover:bg-primary group-hover:text-on-primary group-hover:border-primary px-3 py-1 rounded-lg shrink-0 transition-colors"
              >
                <Play class="w-3.5 h-3.5 shrink-0" :stroke-width="2.4" />
                <span>{{ item.isStarting ? 'Đang mở...' : 'Làm bài' }}</span>
              </span>
            </template>
          </div>

          <h2 class="text-base sm:text-lg font-extrabold text-text-primary">
            {{ item.exam.title }}
          </h2>

          <div
            class="space-y-2 text-xs text-text-secondary bg-surface-container-low p-3.5 rounded-xl border border-border"
          >
            <div class="flex items-center gap-2">
              <Calendar class="w-4 h-4 text-primary-text shrink-0" :stroke-width="2.2" />
              <span class="font-mono tabular-nums">
                {{ item.isManual ? 'Ngày & Giờ:' : 'Ngày giờ thi:' }}{{ ' ' }}
                <strong :class="item.isUrgent ? 'text-error' : 'text-text-primary'">
                  {{ item.formattedExamAt }}
                </strong>
              </span>
            </div>
            <div v-if="!item.isManual || item.exam.duration_minutes" class="flex items-center gap-2">
              <Clock class="w-4 h-4 text-primary-text shrink-0" :stroke-width="2.2" />
              <span class="font-mono tabular-nums">
                Thời gian làm bài: <strong class="text-text-primary">{{ item.exam.duration_minutes ?? 60 }} phút</strong>
              </span>
            </div>
            <div v-if="!item.isManual || item.exam.location" class="flex items-center gap-2">
              <MapPin class="w-4 h-4 text-primary-text shrink-0" :stroke-width="2.2" />
              <span>
                Hình thức / Nền tảng:{{ ' ' }}
                <strong class="text-text-primary">{{ item.exam.location || 'Làm bài trực tuyến trên EduSense Portal' }}</strong>
              </span>
            </div>
          </div>
        </div>

        <p
          v-if="item.exam.notes"
          class="text-xs text-text-secondary pt-2 border-t border-border"
        >
          {{ formatShortExamNote(item.exam.notes) }}
        </p>
      </Card>
    </div>

    <!-- Modal Thêm lịch mới -->
    <Modal
      :is-open="isFormOpen"
      title="Thêm lịch mới"
      @close="isFormOpen = false"
    >
      <form class="space-y-4" @submit.prevent="handleSubmitExam">
        <div class="space-y-1.5">
          <span class="block text-sm font-medium text-text-primary">
            Loại lịch *
          </span>
          <div class="grid grid-cols-2 gap-2.5" role="radiogroup" aria-label="Loại lịch">
            <label
              :class="[
                'flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl border text-xs sm:text-sm font-medium cursor-pointer transition-colors',
                formScheduleType === 'study'
                  ? 'border-primary bg-primary-container/50 text-on-primary-container'
                  : 'border-outline bg-surface text-text-primary hover:bg-surface-container-low',
              ]"
            >
              <input
                v-model="formScheduleType"
                type="radio"
                name="scheduleType"
                value="study"
                class="accent-primary"
              />
              <span>Tự ôn tập</span>
            </label>
            <label
              :class="[
                'flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl border text-xs sm:text-sm font-medium cursor-pointer transition-colors',
                formScheduleType === 'exam'
                  ? 'border-primary bg-primary-container/50 text-on-primary-container'
                  : 'border-outline bg-surface text-text-primary hover:bg-surface-container-low',
              ]"
            >
              <input
                v-model="formScheduleType"
                type="radio"
                name="scheduleType"
                value="exam"
                class="accent-primary"
              />
              <span>Lịch thi</span>
            </label>
          </div>
        </div>

        <div class="space-y-1.5">
          <label class="block text-sm font-medium text-text-primary">
            Môn học *
          </label>
          <select
            v-model="formCourseId"
            required
            class="w-full px-3.5 py-2.5 rounded-xl border border-outline bg-surface text-xs sm:text-sm text-text-primary focus:outline-none focus:ring-2 focus:ring-primary"
          >
            <option v-for="c in courses" :key="c.id" :value="c.id" class="bg-surface text-text-primary">
              {{ c.course_code ? `[${c.course_code}] ${c.name}` : c.name }}
            </option>
          </select>
        </div>

        <Input
          v-model="formTitle"
          label="Tên *"
          :placeholder="
            formScheduleType === 'study'
              ? 'VD: Ôn tập Chương 2 / Tự học nhóm'
              : 'VD: Thi cuối kỳ Cấu trúc Dữ liệu & Giải thuật'
          "
          required
        />

        <Input
          v-model="formExamAt"
          label="Ngày & Giờ *"
          type="datetime-local"
          step="60"
          required
        />

        <Input
          v-model="formNotes"
          label="Ghi chú"
          placeholder="VD: Chuẩn bị tài liệu và xem lại các câu hỏi trọng tâm..."
        />

        <div class="pt-2 flex justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            @click="isFormOpen = false"
          >
            Hủy
          </Button>
          <Button
            type="submit"
            variant="primary"
            size="sm"
            :is-loading="createMutation.isPending.value"
          >
            Lưu lịch
          </Button>
        </div>
      </form>
    </Modal>

    <!-- Modal xác nhận xóa lịch người dùng -->
    <Modal
      :is-open="Boolean(deleteTarget)"
      title="Xóa lịch đã tạo?"
      @close="deleteTarget = null"
    >
      <div class="space-y-4">
        <p class="text-sm text-text-secondary">
          Bạn có chắc muốn xóa lịch
          <strong class="text-text-primary">{{ deleteTarget?.title }}</strong>
          không? Thao tác này sẽ xóa lịch khỏi danh sách và thời khóa biểu.
        </p>
        <div class="flex justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            @click="deleteTarget = null"
          >
            Hủy
          </Button>
          <Button
            type="button"
            variant="danger"
            size="sm"
            :is-loading="deleteMutation.isPending.value"
            @click="handleConfirmDelete"
          >
            Xóa lịch
          </Button>
        </div>
      </div>
    </Modal>
  </div>
</template>
