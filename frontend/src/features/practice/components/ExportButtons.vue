<script setup lang="ts">
import { nextTick, onUnmounted, ref, watch } from 'vue';
import { Download, FileSpreadsheet, FileText } from 'lucide-vue-next';
import Button from '../../../components/ui/Button.vue';
import { exportPracticeAttempt } from '../../../api/practice';
import { exportQuestionBank } from '../../../api/questionBanks';
import { useUIStore } from '../../../stores/ui';

const props = withDefaults(
  defineProps<{
    target: 'bank' | 'attempt';
    targetId: string;
    canExportWithAnswers?: boolean;
    compact?: boolean;
    disabled?: boolean;
  }>(),
  {
    canExportWithAnswers: false,
    compact: false,
    disabled: false,
  },
);

const uiStore = useUIStore();
const isMenuOpen = ref(false);
const activeActionKey = ref<string | null>(null);
const triggerWrapperRef = ref<HTMLElement | null>(null);
const menuRef = ref<HTMLElement | null>(null);
const menuStyle = ref<Record<string, string>>({});

const updateMenuPosition = () => {
  const triggerEl = triggerWrapperRef.value;
  if (!triggerEl || typeof window === 'undefined') return;
  const rect = triggerEl.getBoundingClientRect();
  const menuWidth = menuRef.value?.offsetWidth || 240;
  const menuHeight = menuRef.value?.offsetHeight || 220;
  const margin = 8;
  const gap = 6;

  let left = rect.right - menuWidth;
  left = Math.max(margin, Math.min(left, window.innerWidth - menuWidth - margin));

  const spaceBelow = window.innerHeight - rect.bottom - margin;
  const spaceAbove = rect.top - margin;
  const openUpward = spaceBelow < menuHeight && spaceAbove > spaceBelow;

  const top = openUpward
    ? Math.max(margin, rect.top - menuHeight - gap)
    : Math.min(window.innerHeight - menuHeight - margin, rect.bottom + gap);

  menuStyle.value = {
    top: `${Math.round(top)}px`,
    left: `${Math.round(left)}px`,
  };
};

const handleEscape = (e: KeyboardEvent) => {
  if (e.key === 'Escape') {
    isMenuOpen.value = false;
  }
};

const handleViewportChange = () => {
  if (isMenuOpen.value) {
    updateMenuPosition();
  }
};

watch(isMenuOpen, async (open) => {
  if (typeof window === 'undefined') return;
  if (open) {
    updateMenuPosition();
    await nextTick();
    updateMenuPosition();
    window.addEventListener('resize', handleViewportChange);
    window.addEventListener('scroll', handleViewportChange, true);
    window.addEventListener('keydown', handleEscape);
  } else {
    window.removeEventListener('resize', handleViewportChange);
    window.removeEventListener('scroll', handleViewportChange, true);
    window.removeEventListener('keydown', handleEscape);
  }
});

onUnmounted(() => {
  if (typeof window === 'undefined') return;
  window.removeEventListener('resize', handleViewportChange);
  window.removeEventListener('scroll', handleViewportChange, true);
  window.removeEventListener('keydown', handleEscape);
});

const triggerExport = async (
  fmt: 'pdf' | 'docx',
  mode: 'questions_only' | 'with_answers' = 'questions_only',
) => {
  if (activeActionKey.value || props.disabled) return;
  const key = `${fmt}:${mode}`;
  activeActionKey.value = key;
  isMenuOpen.value = false;

  try {
    const result =
      props.target === 'attempt'
        ? await exportPracticeAttempt(props.targetId, fmt)
        : await exportQuestionBank(props.targetId, fmt, mode);

    uiStore.addToast({
      title: `Đã xuất tệp ${fmt.toUpperCase()}`,
      description: `Tải xuống thành công "${result.filename}".`,
      variant: 'success',
    });
  } catch (err: unknown) {
    uiStore.addToast({
      title: `Không thể xuất tệp ${fmt.toUpperCase()}`,
      description:
        err instanceof Error && err.message
          ? err.message
          : 'Vui lòng thử lại sau.',
      variant: 'error',
    });
  } finally {
    activeActionKey.value = null;
  }
};
</script>

<template>
  <!-- Attempt Review Mode: 2 direct buttons (PDF & DOCX) -->
  <div v-if="target === 'attempt'" class="inline-flex flex-wrap items-center gap-2">
    <Button
      variant="outline"
      :size="compact ? 'sm' : 'md'"
      :disabled="disabled || Boolean(activeActionKey)"
      :is-loading="activeActionKey === 'pdf:questions_only'"
      @click="triggerExport('pdf')"
    >
      <template #leftIcon>
        <FileText class="w-3.5 h-3.5 text-error" />
      </template>
      Xuất PDF
    </Button>
    <Button
      variant="outline"
      :size="compact ? 'sm' : 'md'"
      :disabled="disabled || Boolean(activeActionKey)"
      :is-loading="activeActionKey === 'docx:questions_only'"
      @click="triggerExport('docx')"
    >
      <template #leftIcon>
        <FileSpreadsheet class="w-3.5 h-3.5 text-primary-text" />
      </template>
      Xuất DOCX
    </Button>
  </div>

  <!-- Question Bank Mode: Dropdown menu with PDF/DOCX × questions_only / with_answers -->
  <div v-else ref="triggerWrapperRef" class="relative inline-block">
    <Button
      type="button"
      variant="outline"
      size="sm"
      class="whitespace-nowrap"
      :title="
        canExportWithAnswers
          ? 'Xuất đề (đã mở khóa đáp án & giải thích)'
          : 'Xuất chỉ đề bài (hoàn thành bài làm để mở khóa đáp án)'
      "
      :disabled="disabled || Boolean(activeActionKey)"
      :is-loading="Boolean(activeActionKey)"
      :aria-expanded="isMenuOpen"
      aria-haspopup="menu"
      @click="isMenuOpen = !isMenuOpen"
    >
      <template #leftIcon>
        <Download class="w-3.5 h-3.5 shrink-0" />
      </template>
      <span>{{ compact ? 'Xuất' : 'Xuất đề' }}</span>
    </Button>

    <Teleport to="body">
      <div
        v-if="isMenuOpen"
        class="fixed inset-0 z-[70]"
        aria-hidden="true"
        @click="isMenuOpen = false"
      />

      <div
        v-if="isMenuOpen"
        ref="menuRef"
        role="menu"
        :style="menuStyle"
        class="fixed z-[80] w-60 rounded-xl border border-border bg-surface shadow-lg py-1.5 text-xs"
      >
      <p class="px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-text-muted">
        Chỉ đề bài (tự làm)
      </p>
      <button
        type="button"
        role="menuitem"
        class="w-full px-3 py-2 text-left flex items-center gap-2 text-text-primary hover:bg-surface-container-low cursor-pointer"
        @click="triggerExport('pdf', 'questions_only')"
      >
        <FileText class="w-3.5 h-3.5 text-error shrink-0" aria-hidden="true" />
        <span>Tải PDF — Chỉ đề bài</span>
      </button>
      <button
        type="button"
        role="menuitem"
        class="w-full px-3 py-2 text-left flex items-center gap-2 text-text-primary hover:bg-surface-container-low cursor-pointer"
        @click="triggerExport('docx', 'questions_only')"
      >
        <FileSpreadsheet class="w-3.5 h-3.5 text-primary-text shrink-0" aria-hidden="true" />
        <span>Tải DOCX — Chỉ đề bài</span>
      </button>

      <div class="my-1 border-t border-border" />
      <p class="px-3 py-1 text-[10px] font-bold uppercase tracking-wider text-text-muted">
        Kèm đáp án &amp; giải thích
      </p>
      <button
        type="button"
        role="menuitem"
        :disabled="!canExportWithAnswers"
        :title="
          canExportWithAnswers
            ? 'Xuất PDF kèm đáp án chuẩn và nhãn CLO'
            : 'Cần hoàn thành ít nhất 1 lượt làm bài được chấm điểm trước khi xuất kèm đáp án'
        "
        class="w-full px-3 py-2 text-left flex items-center gap-2 text-text-primary hover:bg-surface-container-low cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
        @click="triggerExport('pdf', 'with_answers')"
      >
        <FileText class="w-3.5 h-3.5 text-error shrink-0" aria-hidden="true" />
        <span>Tải PDF — Kèm đáp án</span>
      </button>
      <button
        type="button"
        role="menuitem"
        :disabled="!canExportWithAnswers"
        :title="
          canExportWithAnswers
            ? 'Xuất DOCX kèm đáp án chuẩn và nhãn CLO'
            : 'Cần hoàn thành ít nhất 1 lượt làm bài được chấm điểm trước khi xuất kèm đáp án'
        "
        class="w-full px-3 py-2 text-left flex items-center gap-2 text-text-primary hover:bg-surface-container-low cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed"
        @click="triggerExport('docx', 'with_answers')"
      >
        <FileSpreadsheet class="w-3.5 h-3.5 text-primary-text shrink-0" aria-hidden="true" />
        <span>Tải DOCX — Kèm đáp án</span>
      </button>
      </div>
    </Teleport>
  </div>
</template>
