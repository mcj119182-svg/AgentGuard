<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowDown, Clock, Refresh } from '@element-plus/icons-vue'
import type { AuditEvent } from '@/types'
import { formatDateTime } from '@/utils/format'

type TimelineType = 'primary' | 'success' | 'warning' | 'danger' | 'info'
type CardTone = 'allow' | 'deny' | 'failed' | 'neutral'
type DecisionTagType = 'success' | 'danger' | 'info'

interface AuditFact {
  label: string
  value: string
}

interface AuditRow {
  key: string
  sequence: string
  event: AuditEvent
  label: string | null
  timelineType: TimelineType
  tone: CardTone
  decision: string | null
  decisionTagType: DecisionTagType
  facts: AuditFact[]
  actorText: string
  payloadJson: string
}

const props = defineProps<{
  events: AuditEvent[]
  loading: boolean
  error: string | null
}>()

const emit = defineEmits<{
  retry: []
}>()

const EVENT_LABELS: Record<string, string> = {
  'task.created': '任务已创建',
  'task.running': 'Worker 已领取并开始执行',
  'task.completed': '任务执行完成',
  'task.failed': '任务执行失败',
  'task.requeued': '租约过期，任务重新排队',
  'tool.call.allowed': '工具调用已允许',
  'tool.call.denied': '工具调用已拒绝',
  'tool.call.failed': '工具调用失败',
}

const expanded = ref<Record<string, boolean>>({})

watch(
  () => props.events,
  () => {
    expanded.value = {}
  },
)

function payloadText(event: AuditEvent, key: string): string | null {
  const value = event.payload?.[key]
  if (typeof value === 'string' && value.trim()) return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return null
}

function resolveTone(event: AuditEvent, decision: string | null): CardTone {
  const normalized = decision?.toLowerCase()
  if (normalized === 'deny') return 'deny'
  if (normalized === 'allow') return 'allow'
  if (event.event_type.toLowerCase().includes('failed')) return 'failed'
  return 'neutral'
}

function resolveTimelineType(tone: CardTone): TimelineType {
  if (tone === 'deny') return 'danger'
  if (tone === 'allow') return 'success'
  if (tone === 'failed') return 'warning'
  return 'primary'
}

function resolveDecisionTagType(decision: string): DecisionTagType {
  const normalized = decision.toLowerCase()
  if (normalized === 'deny') return 'danger'
  if (normalized === 'allow') return 'success'
  return 'info'
}

function buildFacts(event: AuditEvent): AuditFact[] {
  const facts: AuditFact[] = []
  const reasonCode = payloadText(event, 'reason_code')
  if (reasonCode) facts.push({ label: 'reason_code', value: reasonCode })
  const tool = payloadText(event, 'tool')
  if (tool) facts.push({ label: 'tool', value: tool })
  const path = payloadText(event, 'path')
  if (path) facts.push({ label: 'path', value: path })
  const action = payloadText(event, 'action')
  if (action) facts.push({ label: 'action', value: action })
  return facts
}

const rows = computed<AuditRow[]>(() =>
  props.events.map((event, index) => {
    const decision = payloadText(event, 'decision')
    const tone = resolveTone(event, decision)
    const payload = event.payload ?? {}
    let payloadJson = '{}'
    try {
      payloadJson = JSON.stringify(payload, null, 2)
    } catch {
      payloadJson = String(payload)
    }
    return {
      key: event.event_id || `event-${event.id}`,
      sequence: String(index + 1).padStart(2, '0'),
      event,
      label: EVENT_LABELS[event.event_type] ?? null,
      timelineType: resolveTimelineType(tone),
      tone,
      decision,
      decisionTagType: decision ? resolveDecisionTagType(decision) : 'info',
      facts: buildFacts(event),
      actorText: event.actor_id ? `${event.actor_type}:${event.actor_id}` : event.actor_type,
      payloadJson,
    }
  }),
)

function togglePayload(key: string): void {
  expanded.value = { ...expanded.value, [key]: !expanded.value[key] }
}
</script>

<template>
  <section class="ag-card audit-panel" aria-labelledby="audit-title">
    <div class="audit-head">
      <div>
        <p class="eyebrow">AUDIT TRAIL</p>
        <h2 id="audit-title" class="section-title">审计时间线</h2>
      </div>
      <div class="audit-head__meta">
        <div class="audit-legend" aria-label="决策颜色图例">
          <span class="audit-legend__item">
            <i class="legend-dot legend-dot--allow" aria-hidden="true" />allow
          </span>
          <span class="audit-legend__item">
            <i class="legend-dot legend-dot--deny" aria-hidden="true" />deny
          </span>
        </div>
        <el-tag type="info" effect="plain" round class="audit-count">
          {{ events.length }} 条事件
        </el-tag>
      </div>
    </div>
    <p class="audit-sub">按时间升序展示。payload 默认折叠，展开可查看后端写入的原始 JSON。</p>

    <div v-if="error" class="audit-error">
      <el-alert
        type="error"
        :title="error"
        description="审计记录加载失败，请确认任务权限或稍后重试。"
        show-icon
        :closable="false"
      />
      <el-button :icon="Refresh" :loading="loading" @click="emit('retry')">
        重新加载审计
      </el-button>
    </div>

    <div v-else-if="loading && !events.length" class="audit-loading" aria-label="审计记录加载中">
      <el-skeleton animated :rows="5" />
      <span class="audit-loading__text">正在读取审计事件…</span>
    </div>

    <div v-else-if="!rows.length" class="audit-empty">
      <el-empty description="暂无审计事件" :image-size="72" />
    </div>

    <div
      v-else
      v-loading="loading"
      class="audit-timeline-wrap"
      element-loading-text="正在刷新审计…"
    >
      <el-timeline class="audit-timeline">
        <el-timeline-item
          v-for="row in rows"
          :key="row.key"
          :type="row.timelineType"
          :hollow="false"
          hide-timestamp
        >
          <article class="audit-item" :class="`audit-item--${row.tone}`">
            <header class="audit-item__head">
              <div class="audit-item__title">
                <span class="audit-seq">{{ row.sequence }}</span>
                <code class="audit-event-type">{{ row.event.event_type }}</code>
                <span v-if="row.label" class="audit-event-label">{{ row.label }}</span>
              </div>
              <div class="audit-item__meta">
                <el-tag
                  v-if="row.decision"
                  :type="row.decisionTagType"
                  effect="dark"
                  size="small"
                  round
                  class="decision-tag"
                >
                  {{ row.decision }}
                </el-tag>
                <span class="audit-time">
                  <el-icon :size="13"><Clock /></el-icon>
                  {{ formatDateTime(row.event.created_at) }}
                </span>
              </div>
            </header>

            <div v-if="row.facts.length" class="audit-facts">
              <span v-for="fact in row.facts" :key="fact.label" class="audit-fact">
                <span class="audit-fact__label">{{ fact.label }}</span>
                <code class="audit-fact__value">{{ fact.value }}</code>
              </span>
            </div>

            <footer class="audit-item__foot">
              <div class="audit-actor">
                <span>actor</span>
                <code>{{ row.actorText }}</code>
                <template v-if="row.event.tool_call_id">
                  <span class="audit-dot">·</span>
                  <span>tool_call_id</span>
                  <code>{{ row.event.tool_call_id }}</code>
                </template>
                <template v-if="row.event.client_call_id">
                  <span class="audit-dot">·</span>
                  <span>client_call_id</span>
                  <code>{{ row.event.client_call_id }}</code>
                </template>
              </div>
              <el-button
                link
                type="primary"
                size="small"
                class="payload-toggle"
                :aria-expanded="expanded[row.key] ? 'true' : 'false'"
                @click="togglePayload(row.key)"
              >
                <span>{{ expanded[row.key] ? '收起 payload' : '展开 payload' }}</span>
                <el-icon class="payload-toggle__icon" :class="{ 'is-open': expanded[row.key] }">
                  <ArrowDown />
                </el-icon>
              </el-button>
            </footer>

            <el-collapse-transition>
              <div v-show="expanded[row.key]" class="payload-panel">
                <div class="payload-panel__label">
                  <span>payload</span>
                  <span>· 原始 JSON</span>
                </div>
                <pre class="raw-json">{{ row.payloadJson }}</pre>
              </div>
            </el-collapse-transition>
          </article>
        </el-timeline-item>
      </el-timeline>
    </div>
  </section>
</template>

<style scoped>
.audit-panel {
  padding: 24px 26px 16px;
}

.audit-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.audit-head__meta {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.audit-legend {
  display: flex;
  align-items: center;
  gap: 12px;
}

.audit-legend__item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #64748b;
  font-family: var(--ag-mono);
  font-size: 11.5px;
  font-weight: 600;
}

.legend-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.legend-dot--allow {
  background: #16a34a;
}

.legend-dot--deny {
  background: #dc2626;
}

.audit-count {
  height: 26px;
  border-radius: 999px;
  font-weight: 600;
}

.audit-sub {
  margin: 8px 0 22px;
  color: var(--ag-muted);
  font-size: 13px;
  line-height: 1.6;
}

.audit-error {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 12px;
  padding: 4px 0 20px;
}

.audit-loading {
  padding: 6px 0 22px;
}

.audit-loading__text {
  display: block;
  margin-top: 8px;
  color: var(--ag-muted);
  font-size: 12px;
}

.audit-empty {
  padding: 4px 0 16px;
}

.audit-timeline-wrap {
  min-height: 90px;
  padding-bottom: 10px;
}

.audit-timeline {
  margin: 0;
  padding-left: 2px;
}

.audit-timeline :deep(.el-timeline-item) {
  padding-bottom: 20px;
}

.audit-timeline :deep(.el-timeline-item:last-child) {
  padding-bottom: 8px;
}

.audit-timeline :deep(.el-timeline-item__tail) {
  border-left: 2px solid #e2e8f0;
}

.audit-timeline :deep(.el-timeline-item__node) {
  box-shadow: 0 0 0 3px #fff;
}

.audit-timeline :deep(.el-timeline-item__wrapper) {
  top: -3px;
  padding-left: 24px;
}

.audit-item {
  padding: 14px 16px;
  border: 1px solid #e2e8f0;
  border-left: 4px solid #2563eb;
  border-radius: 12px;
  background: #fff;
  transition:
    box-shadow 0.2s ease,
    border-color 0.2s ease;
}

.audit-item:hover {
  box-shadow: 0 10px 26px -20px rgba(15, 23, 42, 0.45);
}

.audit-item--allow {
  border-left-color: #16a34a;
  background: linear-gradient(90deg, #f0fdf4 0%, #ffffff 34%);
}

.audit-item--deny {
  border-left-color: #dc2626;
  background: linear-gradient(90deg, #fef2f2 0%, #ffffff 34%);
}

.audit-item--failed {
  border-left-color: #d97706;
  background: linear-gradient(90deg, #fffbeb 0%, #ffffff 34%);
}

.audit-item--neutral {
  border-left-color: #2563eb;
  background: linear-gradient(90deg, #f8fbff 0%, #ffffff 34%);
}

.audit-item__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.audit-item__title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}

.audit-seq {
  display: inline-grid;
  place-items: center;
  min-width: 24px;
  height: 22px;
  padding: 0 5px;
  border-radius: 6px;
  background: #f1f5f9;
  color: #64748b;
  font-family: var(--ag-mono);
  font-size: 11px;
  font-weight: 700;
}

.audit-event-type {
  color: var(--ag-ink);
  font-size: 13px;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.audit-event-label {
  color: var(--ag-muted);
  font-size: 12px;
}

.audit-item__meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.decision-tag {
  font-family: var(--ag-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
}

.audit-time {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #64748b;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.audit-facts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 8px;
  margin-top: 11px;
}

.audit-fact {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  overflow: hidden;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
}

.audit-fact__label {
  padding: 3px 7px;
  border-right: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #64748b;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.audit-fact__value {
  padding: 3px 8px;
  color: #334155;
  font-size: 11.5px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.audit-item__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 11px;
}

.audit-actor {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  min-width: 0;
  color: #94a3b8;
  font-size: 11px;
}

.audit-actor code {
  color: #64748b;
  font-size: 11px;
  overflow-wrap: anywhere;
}

.audit-dot {
  margin: 0 2px;
}

.payload-toggle {
  height: auto;
  padding: 0;
  font-size: 12px;
  font-weight: 600;
}

.payload-toggle__icon {
  margin-left: 3px;
  transition: transform 0.2s ease;
}

.payload-toggle__icon.is-open {
  transform: rotate(180deg);
}

.payload-panel {
  margin-top: 8px;
}

.payload-panel__label {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 10px;
  color: #94a3b8;
  font-family: var(--ag-mono);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.payload-panel .raw-json {
  margin-top: 6px;
}

@media (max-width: 720px) {
  .audit-panel {
    padding: 20px 16px 12px;
  }

  .audit-timeline :deep(.el-timeline-item__wrapper) {
    padding-left: 20px;
  }

  .audit-item {
    padding: 12px;
  }
}
</style>
