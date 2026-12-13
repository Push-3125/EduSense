<script setup lang="ts">
import { computed, onMounted, ref, useAttrs, useId, useSlots, watch } from 'vue';

defineOptions({
  inheritAttrs: false,
});

const model = defineModel<string | number>({ default: '' });

const props = withDefaults(
  defineProps<{
    label?: string;
    error?: string;
    helperText?: string;
    id?: string;
    className?: string;
  }>(),
  {
    className: '',
  },
);

const attrs = useAttrs();
const slots = useSlots();
const generatedId = useId();
const inputId = props.id ?? generatedId;
const temporalInputRef = ref<HTMLInputElement | null>(null);

const isTemporalInput = computed(() => {
  const typeAttr = String(attrs.type ?? '').toLowerCase();
  return typeAttr === 'datetime-local' || typeAttr === 'date' || typeAttr === 'time';
});

const inputClasses = computed(
  () =>
    `w-full min-h-[42px] rounded-xl bg-surface border px-3.5 py-2 text-sm text-text-primary placeholder:text-text-muted transition-colors focus:outline-none focus:ring-2 focus:ring-primary focus:border-primary disabled:bg-disabled-bg disabled:text-disabled-on disabled:cursor-not-allowed ${
      slots.leftIcon ? 'pl-10' : ''
    } ${props.error ? 'border-error' : 'border-outline'} ${props.className}`,
);

const syncTemporalElement = (val: string | number) => {
  const el = temporalInputRef.value;
  if (!el) return;
  const next = String(val ?? '');
  // Avoid wiping out browser's in-progress segment typing while user is editing
  if (typeof document !== 'undefined' && document.activeElement === el && next === '') {
    return;
  }
  if (el.value !== next) {
    el.value = next;
  }
};

onMounted(() => {
  if (isTemporalInput.value) {
    syncTemporalElement(model.value);
  }
});

watch(model, (val) => {
  if (isTemporalInput.value) {
    syncTemporalElement(val);
  }
});

const handleTemporalInput = (event: Event) => {
  const target = event.target as HTMLInputElement;
  if (target.value !== '') {
    model.value = target.value;
  }
};

const handleTemporalChange = (event: Event) => {
  const target = event.target as HTMLInputElement;
  model.value = target.value;
};
</script>

<template>
  <div class="w-full space-y-1.5">
    <label v-if="label" :for="inputId" class="block text-sm font-medium text-text-primary">
      {{ label }}
    </label>
    <div class="relative">
      <span
        v-if="$slots.leftIcon"
        class="absolute inset-y-0 left-0 pl-3.5 flex items-center text-text-secondary pointer-events-none [&>svg]:w-4.5 [&>svg]:h-4.5 [&>svg]:stroke-[2.2]"
      >
        <slot name="leftIcon" />
      </span>
      <input
        v-if="isTemporalInput"
        :id="inputId"
        ref="temporalInputRef"
        :aria-invalid="Boolean(error)"
        :aria-describedby="error ? `${inputId}-error` : undefined"
        :class="inputClasses"
        v-bind="$attrs"
        @input="handleTemporalInput"
        @change="handleTemporalChange"
      />
      <input
        v-else
        :id="inputId"
        v-model="model"
        :aria-invalid="Boolean(error)"
        :aria-describedby="error ? `${inputId}-error` : undefined"
        :class="inputClasses"
        v-bind="$attrs"
      />
    </div>
    <p v-if="error" :id="`${inputId}-error`" class="text-xs font-medium text-error" role="alert">
      {{ error }}
    </p>
    <p v-else-if="helperText" class="text-xs text-text-muted">
      {{ helperText }}
    </p>
  </div>
</template>
