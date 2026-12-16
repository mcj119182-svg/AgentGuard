<script setup lang="ts">
import { computed } from 'vue'

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

const props = withDefaults(
  defineProps<{
    status?: string | null
    loading?: boolean
    error?: string | null
  }>(),
  { status: null, loading: false, error: null },
)

const STATUS_META: Record<string, { type: TagType; label: string }> = {
  queued: { type: 'info', label: '排队中' },
  running: { type: 'primary', label: '运行中' },
  completed: { type: 'success', label: '已完成' },
  failed: { type: 'danger', label: '失败' },
}

const meta = computed<{ type: TagType; label: string; code: string }>(() => {
  if (props.error) return { type: 'danger', label: '不可访问', code: '不可访问' }
  if (props.status) {
    const known = STATUS_META[props.status]
    return known
      ? { ...known, code: props.status }
      : { type: 'info', label: '未知状态', code: props.status }
  }
  if (props.loading) return { type: 'info', label: '同步中', code: '同步中' }
  return { type: 'info', label: '未知状态', code: '未知状态' }
})
</script>

<template>
  <el-tooltip :content="error ?? ''" :disabled="!error" placement="top">
    <el-tag
      :type="meta.type"
      effect="light"
      round
      class="status-tag"
      :class="{ 'is-pulsing': loading && !error }"
    >
      <span class="status-tag__dot" aria-hidden="true" />
      <span class="status-tag__code">{{ meta.code }}</span>
      <span v-if="meta.label !== meta.code" class="status-tag__label">{{ meta.label }}</span>
    </el-tag>
  </el-tooltip>
</template>

<style scoped>
.status-tag {
  height: 28px;
  padding: 0 11px;
  border-radius: 999px;
  font-family: var(--ag-mono);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

.status-tag :deep(.el-tag__content) {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.status-tag__dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}

.status-tag__code {
  line-height: 1;
}

.status-tag__label {
  font-family: var(--ag-sans);
  font-size: 11px;
  font-weight: 500;
  opacity: 0.78;
}

.status-tag.is-pulsing .status-tag__dot {
  animation: status-pulse 1.1s ease-in-out infinite;
}

@keyframes status-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.35;
    transform: scale(0.8);
  }
}
</style>
