<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, Clock, CopyDocument, Key, Loading, Refresh } from '@element-plus/icons-vue'
import { getTask, getTaskAudit, getTaskToken } from '@/api/tasks'
import AuditTimeline from '@/components/AuditTimeline.vue'
import AuthorizationSnapshot from '@/components/AuthorizationSnapshot.vue'
import StatusTag from '@/components/StatusTag.vue'
import { getTemplateOption } from '@/constants/templates'
import type { AuditEvent, TaskDetail, TaskTokenResponse } from '@/types'
import { copyText } from '@/utils/clipboard'
import { getErrorMessage } from '@/utils/error'
import { formatCountdown, formatDateTime, formatEpoch, maskToken } from '@/utils/format'

const route = useRoute()
const router = useRouter()

const taskId = computed(() => {
  const raw = route.params.id
  return Array.isArray(raw) ? (raw[0] ?? '') : (raw ?? '')
})

const task = ref<TaskDetail | null>(null)
const auditEvents = ref<AuditEvent[]>([])
const detailLoading = ref(false)
const auditLoading = ref(false)
const detailError = ref('')
const auditError = ref('')
const refreshing = computed(() => detailLoading.value || auditLoading.value)

let detailSequence = 0
let auditSequence = 0
let disposed = false
let detailPollTimer: number | null = null
const DETAIL_POLL_INTERVAL_MS = 1500

const tokenDialogVisible = ref(false)
const tokenLoading = ref(false)
const tokenError = ref('')
const tokenData = ref<TaskTokenResponse | null>(null)
const tokenExpiresAt = ref(0)
const tokenRemaining = ref(0)
const showFullToken = ref(false)
let tokenTimer: number | null = null
let tokenSequence = 0

const tokenExpired = computed(
  () => Boolean(tokenData.value) && tokenExpiresAt.value > 0 && tokenRemaining.value <= 0,
)

const tokenRemainingPercent = computed(() => {
  const expiresIn = tokenData.value?.expires_in ?? 0
  if (expiresIn <= 0 || tokenRemaining.value <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((tokenRemaining.value / expiresIn) * 100)))
})

const tokenProgressStatus = computed<'' | 'success' | 'warning' | 'exception'>(() => {
  if (tokenExpired.value) return 'exception'
  if (tokenRemaining.value <= 60) return 'warning'
  return 'success'
})

const tokenStateLabel = computed(() => {
  if (!tokenData.value) return '未获取'
  if (tokenExpired.value) return '已过期'
  if (tokenRemaining.value <= 60) return '即将过期'
  return '有效'
})

const tokenStateTagType = computed<'success' | 'warning' | 'danger' | 'info'>(() => {
  if (!tokenData.value) return 'info'
  if (tokenExpired.value) return 'danger'
  if (tokenRemaining.value <= 60) return 'warning'
  return 'success'
})

const tokenActionLabel = computed(() => {
  if (!tokenData.value) return '重试获取'
  return tokenExpired.value ? '重新获取令牌' : '重新获取'
})

const displayedToken = computed(() => {
  if (!tokenData.value) return ''
  if (showFullToken.value && !tokenExpired.value) return tokenData.value.access_token
  return maskToken(tokenData.value.access_token)
})

const quotaPercent = computed(() => {
  if (!task.value || task.value.max_tool_calls <= 0) return 0
  return Math.min(
    100,
    Math.round((task.value.tool_call_count / task.value.max_tool_calls) * 100),
  )
})

const quotaStatus = computed<'' | 'success' | 'warning' | 'exception'>(() => {
  if (!task.value) return ''
  if (task.value.max_tool_calls > 0 && task.value.tool_call_count >= task.value.max_tool_calls) {
    return 'exception'
  }
  if (quotaPercent.value >= 80) return 'warning'
  return ''
})

const templateName = computed(() => {
  if (!task.value) return ''
  return getTemplateOption(task.value.template_id)?.name ?? ''
})

const formattedExecutionArguments = computed(() => {
  const args = task.value?.execution_config?.arguments
  if (!args) return ''
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return String(args)
  }
})

const formattedResultPayload = computed(() => {
  if (!task.value?.result_payload) return ''
  try {
    return JSON.stringify(task.value.result_payload, null, 2)
  } catch {
    return String(task.value.result_payload)
  }
})

watch(tokenExpired, (expired) => {
  if (!expired) return
  showFullToken.value = false
  ElMessage.warning('任务令牌已过期，需要重新获取')
})

function stopTokenTimer(): void {
  if (tokenTimer !== null) {
    window.clearInterval(tokenTimer)
    tokenTimer = null
  }
}

function updateTokenRemaining(): void {
  if (!tokenData.value || tokenExpiresAt.value <= 0) {
    tokenRemaining.value = 0
    return
  }
  tokenRemaining.value = Math.max(0, Math.ceil((tokenExpiresAt.value - Date.now()) / 1000))
  if (tokenRemaining.value <= 0) {
    stopTokenTimer()
  }
}

function startTokenTimer(): void {
  stopTokenTimer()
  tokenTimer = window.setInterval(updateTokenRemaining, 250)
}

function resetTokenState(): void {
  tokenSequence += 1
  stopTokenTimer()
  tokenDialogVisible.value = false
  tokenLoading.value = false
  tokenError.value = ''
  tokenData.value = null
  tokenExpiresAt.value = 0
  tokenRemaining.value = 0
  showFullToken.value = false
}

async function acquireToken(): Promise<void> {
  if (!taskId.value) return
  const sequence = ++tokenSequence
  const id = taskId.value
  tokenDialogVisible.value = true
  tokenLoading.value = true
  tokenError.value = ''

  try {
    const data = await getTaskToken(id)
    if (disposed || sequence !== tokenSequence) return

    tokenExpiresAt.value = Date.now() + Math.max(0, data.expires_in) * 1000
    tokenRemaining.value = Math.max(0, data.expires_in)
    showFullToken.value = false
    tokenData.value = data
    updateTokenRemaining()
    if (tokenRemaining.value > 0) {
      startTokenTimer()
    } else {
      stopTokenTimer()
    }
  } catch (error) {
    if (disposed || sequence !== tokenSequence) return
    tokenError.value = getErrorMessage(error)
  } finally {
    if (!disposed && sequence === tokenSequence) {
      tokenLoading.value = false
    }
  }
}

async function handleCopyToken(): Promise<void> {
  if (!tokenData.value || tokenExpired.value) return
  try {
    await copyText(tokenData.value.access_token)
    ElMessage.success('任务令牌已复制到剪贴板')
  } catch (error) {
    ElMessage.error(`复制失败：${getErrorMessage(error)}，请打开“显示完整”后手动复制`)
  }
}

async function handleCopyTaskId(): Promise<void> {
  if (!task.value) return
  try {
    await copyText(task.value.id)
    ElMessage.success('任务 ID 已复制')
  } catch (error) {
    ElMessage.error(`复制失败：${getErrorMessage(error)}`)
  }
}

async function fetchDetail(silent = false): Promise<void> {
  const id = taskId.value
  if (!id) return
  const sequence = ++detailSequence
  detailLoading.value = true
  detailError.value = ''
  try {
    const data = await getTask(id, { silent })
    if (disposed || sequence !== detailSequence) return
    task.value = data
  } catch (error) {
    if (disposed || sequence !== detailSequence) return
    task.value = null
    detailError.value = getErrorMessage(error)
  } finally {
    if (!disposed && sequence === detailSequence) {
      detailLoading.value = false
    }
  }
}

async function fetchAudit(silent = false): Promise<void> {
  const id = taskId.value
  if (!id) return
  const sequence = ++auditSequence
  auditLoading.value = true
  auditError.value = ''
  try {
    const data = await getTaskAudit(id, { silent })
    if (disposed || sequence !== auditSequence) return
    auditEvents.value = Array.isArray(data) ? data : []
  } catch (error) {
    if (disposed || sequence !== auditSequence) return
    auditEvents.value = []
    auditError.value = getErrorMessage(error)
  } finally {
    if (!disposed && sequence === auditSequence) {
      auditLoading.value = false
    }
  }
}

async function refreshAll(): Promise<void> {
  if (!taskId.value) return
  await Promise.all([fetchDetail(), fetchAudit()])
}

function isTaskPending(): boolean {
  return task.value?.status === 'queued' || task.value?.status === 'running'
}

function startDetailPolling(): void {
  if (detailPollTimer !== null) return
  detailPollTimer = window.setInterval(() => {
    if (disposed || document.hidden) return
    if (!isTaskPending()) return
    if (detailLoading.value || auditLoading.value) return
    void Promise.all([fetchDetail(true), fetchAudit(true)])
  }, DETAIL_POLL_INTERVAL_MS)
}

watch(
  taskId,
  (id) => {
    detailSequence += 1
    auditSequence += 1
    task.value = null
    auditEvents.value = []
    detailError.value = ''
    auditError.value = ''
    detailLoading.value = false
    auditLoading.value = false
    resetTokenState()

    if (!id) {
      detailError.value = '缺少任务 ID'
      return
    }
    void refreshAll()
  },
  { immediate: true },
)

onMounted(() => {
  startDetailPolling()
})

onBeforeUnmount(() => {
  disposed = true
  detailSequence += 1
  auditSequence += 1
  tokenSequence += 1
  stopTokenTimer()
  if (detailPollTimer !== null) {
    window.clearInterval(detailPollTimer)
    detailPollTimer = null
  }
})
</script>

<template>
  <div class="detail-page">
    <div class="detail-topbar">
      <div class="detail-topbar__main">
        <router-link to="/tasks" class="back-link">
          <el-icon :size="14"><ArrowLeft /></el-icon>
          <span>返回任务列表</span>
        </router-link>
        <div class="detail-title-row">
          <h1 class="page-title">任务详情</h1>
          <StatusTag v-if="task" :status="task.status" />
        </div>
        <p v-if="task" class="task-id-line">
          <span>任务 ID</span>
          <code>{{ task.id }}</code>
          <el-button
            link
            type="primary"
            size="small"
            :icon="CopyDocument"
            class="copy-id-btn"
            aria-label="复制任务 ID"
            @click="handleCopyTaskId"
          />
        </p>
      </div>

      <div v-if="task" class="detail-actions">
        <el-button :icon="Refresh" :loading="refreshing" @click="refreshAll">刷新</el-button>
        <span v-if="tokenExpired" class="token-expired-hint">令牌已过期，需重新获取</span>
        <el-button
          v-if="tokenExpired"
          type="primary"
          plain
          :loading="tokenLoading"
          @click="acquireToken"
        >
          重新获取
        </el-button>
        <el-button
          type="primary"
          :icon="Key"
          :disabled="tokenExpired"
          :class="{ 'is-expired-disabled': tokenExpired }"
          @click="acquireToken"
        >
          获取任务令牌
        </el-button>
      </div>
    </div>

    <div v-if="!task && !detailError" class="ag-card detail-skeleton" aria-label="任务加载中">
      <el-skeleton animated :rows="8" />
    </div>

    <section v-else-if="!task" class="ag-card detail-error">
      <el-result icon="error" title="无法加载任务" :sub-title="detailError">
        <template #extra>
          <el-button :icon="ArrowLeft" @click="router.push('/tasks')">返回任务列表</el-button>
          <el-button type="primary" :icon="Refresh" :loading="refreshing" @click="refreshAll">
            重试
          </el-button>
        </template>
      </el-result>
    </section>

    <template v-else>
      <section class="ag-card overview-card" aria-labelledby="overview-title">
        <div class="card-head">
          <div>
            <p class="eyebrow">TASK OVERVIEW</p>
            <h2 id="overview-title" class="section-title">任务概览</h2>
          </div>
          <StatusTag :status="task.status" />
        </div>

        <div class="overview-grid">
          <div class="goal-panel">
            <span class="field-caption">任务目标</span>
            <p class="goal-text">{{ task.goal }}</p>
          </div>

          <div class="quota-panel" :class="{ 'is-full': quotaStatus === 'exception' }">
            <div class="quota-panel__head">
              <span class="field-caption">工具调用额度</span>
              <span class="quota-panel__ratio">tool_call_count / max_tool_calls</span>
            </div>
            <div class="quota-panel__numbers">
              <strong>{{ task.tool_call_count }}</strong>
              <span>/ {{ task.max_tool_calls }}</span>
            </div>
            <el-progress
              :percentage="quotaPercent"
              :stroke-width="8"
              :show-text="false"
              :status="quotaStatus"
            />
            <p class="quota-panel__hint">
              <el-icon :size="13"><Clock /></el-icon>
              <span>已调用 {{ task.tool_call_count }} 次，最多允许 {{ task.max_tool_calls }} 次</span>
            </p>
          </div>
        </div>

        <el-descriptions :column="2" border class="overview-descriptions">
          <el-descriptions-item label="任务 ID" :span="2">
            <code class="desc-mono">{{ task.id }}</code>
          </el-descriptions-item>
          <el-descriptions-item label="授权模板">
            <div class="template-value">
              <code>{{ task.template_id }}</code>
              <span v-if="templateName">{{ templateName }}</span>
            </div>
          </el-descriptions-item>
          <el-descriptions-item label="执行工具">
            <code v-if="task.execution_config" class="execution-tool">{{ task.execution_config.tool_name }}</code>
            <span v-else class="empty-value">未配置</span>
          </el-descriptions-item>
          <el-descriptions-item label="执行尝试">
            {{ task.attempt_count }} 次
          </el-descriptions-item>
          <el-descriptions-item label="任务用户">
            <span class="desc-user">#{{ task.user_id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">
            {{ formatDateTime(task.created_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="开始时间">
            {{ formatDateTime(task.started_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="完成时间">
            {{ formatDateTime(task.finished_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="错误码">
            <code v-if="task.error_code" class="error-code">{{ task.error_code }}</code>
            <span v-else class="empty-value">无</span>
          </el-descriptions-item>
          <el-descriptions-item label="失败原因" :span="2">
            <p v-if="task.error_message" class="error-message">{{ task.error_message }}</p>
            <span v-else class="empty-value">无</span>
          </el-descriptions-item>
          <el-descriptions-item label="执行参数" :span="2">
            <pre v-if="task.execution_config" class="execution-args">{{ formattedExecutionArguments }}</pre>
            <span v-else class="empty-value">任务没有可执行配置</span>
          </el-descriptions-item>
          <el-descriptions-item label="结果摘要" :span="2">
            <p v-if="task.result_summary" class="result-summary">{{ task.result_summary }}</p>
            <span v-else class="empty-value">暂无结果摘要</span>
          </el-descriptions-item>
        </el-descriptions>
      </section>

      <section
        v-if="formattedResultPayload"
        class="ag-card result-card"
        aria-labelledby="result-title"
      >
        <div class="card-head">
          <div>
            <p class="eyebrow">TOOL RESULT</p>
            <h2 id="result-title" class="section-title">工具执行结果</h2>
          </div>
          <el-tag v-if="task.execution_config" type="success" effect="plain" round>
            {{ task.execution_config.tool_name }}
          </el-tag>
        </div>
        <pre class="result-json">{{ formattedResultPayload }}</pre>
      </section>

      <div class="detail-section">
        <AuthorizationSnapshot :authorization="task.authorization" />
      </div>

      <div class="detail-section">
        <AuditTimeline
          :events="auditEvents"
          :loading="auditLoading"
          :error="auditError || null"
          @retry="fetchAudit"
        />
      </div>
    </template>

    <el-dialog
      v-model="tokenDialogVisible"
      width="640px"
      top="9vh"
      :close-on-click-modal="false"
      append-to-body
    >
      <template #header>
        <div class="token-dialog__header">
          <span class="token-dialog__icon">
            <el-icon :size="18"><Key /></el-icon>
          </span>
          <div>
            <h3>任务令牌</h3>
            <p>短期 JWT · 仅供 MCP 客户端访问 MCP Gateway</p>
          </div>
        </div>
      </template>

      <div class="token-dialog__body">
        <el-alert
          v-if="tokenError"
          type="error"
          :title="tokenError"
          description="令牌获取失败，请确认任务状态后重新获取。"
          show-icon
          :closable="false"
          class="token-alert"
        />

        <div v-if="tokenLoading && !tokenData" class="token-loading">
          <el-icon class="is-loading" :size="22"><Loading /></el-icon>
          <span>正在签发任务令牌…</span>
        </div>

        <template v-if="tokenData">
          <div class="token-timer">
            <div class="token-timer__left">
              <span class="token-timer__label">令牌倒计时</span>
              <strong
                class="token-timer__value"
                :class="{
                  'is-warning': !tokenExpired && tokenRemaining <= 60,
                  'is-expired': tokenExpired,
                }"
              >
                {{ formatCountdown(tokenRemaining) }}
              </strong>
            </div>
            <div class="token-timer__right">
              <el-tag :type="tokenStateTagType" effect="light" round class="token-state-tag">
                {{ tokenStateLabel }}
              </el-tag>
              <span class="token-timer__meta">
                {{ tokenData.token_type }} · 有效期 {{ tokenData.expires_in }} 秒
              </span>
            </div>
          </div>

          <el-progress
            :percentage="tokenRemainingPercent"
            :stroke-width="8"
            :show-text="false"
            :status="tokenProgressStatus"
            class="token-progress"
          />

          <div class="token-box" :class="{ 'is-expired': tokenExpired }">
            <div class="token-box__bar">
              <span class="token-box__label">access_token</span>
              <el-switch
                v-model="showFullToken"
                active-text="显示完整"
                :disabled="tokenExpired"
                class="token-switch"
              />
            </div>
            <code class="token-value">{{ displayedToken }}</code>
          </div>

          <div class="token-copy-row">
            <el-button
              type="primary"
              :icon="CopyDocument"
              :disabled="tokenExpired"
              @click="handleCopyToken"
            >
              一键复制
            </el-button>
            <span class="token-copy-meta">
              <template v-if="tokenExpired">令牌已过期，复制已禁用</template>
              <template v-else>有效期至 {{ formatEpoch(tokenExpiresAt) }}</template>
            </span>
          </div>

          <el-alert
            v-if="tokenExpired"
            type="warning"
            title="令牌已过期，需要重新获取"
            description="请点击下方“重新获取令牌”签发新的任务令牌，过期令牌不可继续使用。"
            show-icon
            :closable="false"
            class="token-alert"
          />

          <p class="token-hint">
            仅用于展示和复制给 MCP 客户端配置，本控制台不会使用该令牌调用任何工具。
          </p>
        </template>

        <div v-else-if="!tokenLoading && !tokenError" class="token-empty">
          <span>暂未获取到任务令牌。</span>
          <el-button type="primary" @click="acquireToken">重新获取</el-button>
        </div>
      </div>

      <template #footer>
        <el-button @click="tokenDialogVisible = false">关闭</el-button>
        <el-button
          v-if="tokenData || (!tokenLoading && tokenError)"
          type="primary"
          :loading="tokenLoading"
          @click="acquireToken"
        >
          {{ tokenActionLabel }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.detail-page {
  display: flex;
  flex-direction: column;
}

.detail-topbar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
  margin-bottom: 22px;
}

.detail-topbar__main {
  min-width: 0;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-bottom: 10px;
  border-radius: 6px;
  color: var(--ag-muted);
  font-size: 13px;
  font-weight: 500;
  transition: color 0.18s ease;
}

.back-link:hover {
  color: var(--ag-primary);
}

.detail-title-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.task-id-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin: 8px 0 0;
  color: var(--ag-muted);
  font-size: 12.5px;
}

.task-id-line code {
  padding: 2px 7px;
  border-radius: 6px;
  background: #e9eef6;
  color: #475569;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.copy-id-btn {
  width: 24px;
  height: 24px;
  padding: 0;
  font-size: 12px;
}

.detail-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}

.token-expired-hint {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border: 1px solid #fde68a;
  border-radius: 999px;
  background: #fffbeb;
  color: #b45309;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.is-expired-disabled.is-disabled {
  border-color: #cbd5e1 !important;
  background-color: #e2e8f0 !important;
  color: #94a3b8 !important;
}

.detail-skeleton {
  padding: 28px;
}

.detail-error {
  padding: 14px;
}

.detail-section {
  margin-top: 18px;
}

.overview-card {
  padding: 24px 26px 26px;
}

.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(250px, 0.85fr);
  gap: 16px;
  margin-top: 18px;
}

.goal-panel {
  min-width: 0;
  padding: 16px 18px;
  border: 1px solid #e5eaf2;
  border-radius: 14px;
  background: #fbfcfe;
}

.field-caption {
  display: block;
  color: #7c8aa5;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.goal-text {
  margin: 9px 0 0;
  color: var(--ag-ink);
  font-size: 15px;
  font-weight: 500;
  line-height: 1.75;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.quota-panel {
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-width: 0;
  padding: 16px 18px;
  border: 1px solid #dbe5f8;
  border-radius: 14px;
  background: linear-gradient(150deg, #f5f8ff 0%, #eef4ff 100%);
}

.quota-panel.is-full {
  border-color: #fecaca;
  background: linear-gradient(150deg, #fff7f7 0%, #fef2f2 100%);
}

.quota-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.quota-panel__ratio {
  color: #94a3b8;
  font-family: var(--ag-mono);
  font-size: 10.5px;
}

.quota-panel__numbers {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin: 8px 0 10px;
}

.quota-panel__numbers strong {
  color: var(--ag-ink);
  font-size: 34px;
  font-weight: 700;
  letter-spacing: -0.04em;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}

.quota-panel__numbers span {
  color: #64748b;
  font-size: 16px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.quota-panel__hint {
  display: flex;
  align-items: center;
  gap: 5px;
  margin: 10px 0 0;
  color: #64748b;
  font-size: 12px;
  line-height: 1.5;
}

.overview-descriptions {
  margin-top: 18px;
}

.overview-descriptions :deep(.el-descriptions__cell) {
  padding: 10px 14px !important;
  font-size: 13px;
  vertical-align: top;
}

.overview-descriptions :deep(.el-descriptions__label) {
  width: 92px;
  background: #f8fafc !important;
  color: #64748b !important;
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
}

.overview-descriptions :deep(.el-descriptions__content) {
  background: #fff !important;
  color: var(--ag-text);
  font-variant-numeric: tabular-nums;
}

.desc-mono {
  color: #334155;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.template-value {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.template-value code {
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--ag-primary-50);
  color: var(--ag-primary);
  font-size: 12px;
  font-weight: 600;
}

.template-value span {
  color: var(--ag-muted);
  font-size: 12.5px;
}

.desc-user {
  color: #475569;
  font-family: var(--ag-mono);
  font-size: 12.5px;
}

.error-code {
  padding: 2px 7px;
  border-radius: 6px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 12px;
  font-weight: 600;
}

.result-summary {
  margin: 0;
  color: var(--ag-text);
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.execution-tool {
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--ag-primary-50);
  color: var(--ag-primary);
  font-size: 12px;
  font-weight: 600;
}

.error-message {
  margin: 0;
  color: #b91c1c;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.execution-args {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f8fafc;
  color: #334155;
  font-size: 12px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.result-card {
  margin-top: 18px;
  padding: 24px 26px 26px;
}

.result-json {
  max-height: 560px;
  margin: 16px 0 0;
  padding: 16px;
  overflow: auto;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #f8fafc;
  color: #0f172a;
  font-size: 12.5px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.token-dialog__header {
  display: flex;
  align-items: center;
  gap: 12px;
}

.token-dialog__icon {
  display: grid;
  place-items: center;
  flex: none;
  width: 38px;
  height: 38px;
  border-radius: 11px;
  background: linear-gradient(135deg, #1e46b8 0%, #2563eb 58%, #0d9488 100%);
  color: #fff;
}

.token-dialog__header h3 {
  margin: 0;
  color: var(--ag-ink);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.token-dialog__header p {
  margin: 2px 0 0;
  color: var(--ag-muted);
  font-size: 12.5px;
}

.token-dialog__body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.token-alert {
  border-radius: 10px;
}

.token-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 34px 0 38px;
  color: var(--ag-muted);
  font-size: 13.5px;
}

.token-timer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding: 14px 16px;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  background: #f8fafc;
}

.token-timer__left {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.token-timer__label {
  color: #7c8aa5;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.token-timer__value {
  color: var(--ag-ink);
  font-family: var(--ag-mono);
  font-size: 30px;
  font-weight: 700;
  letter-spacing: -0.02em;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}

.token-timer__value.is-warning {
  color: #b45309;
}

.token-timer__value.is-expired {
  color: #b91c1c;
}

.token-timer__right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 5px;
}

.token-state-tag {
  font-weight: 600;
}

.token-timer__meta {
  color: var(--ag-muted);
  font-size: 12px;
}

.token-progress {
  margin-top: -4px;
}

.token-box {
  overflow: hidden;
  border: 1px solid #dbe2ec;
  border-radius: 14px;
  background: #f8fafc;
}

.token-box.is-expired {
  opacity: 0.82;
}

.token-box__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 9px 14px;
  border-bottom: 1px solid #e5eaf2;
  background: #fff;
}

.token-box__label {
  color: #64748b;
  font-family: var(--ag-mono);
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.05em;
}

.token-switch :deep(.el-switch__label) {
  color: #64748b;
  font-size: 12px;
  font-weight: 500;
}

.token-switch :deep(.el-switch__label.is-active) {
  color: var(--ag-primary);
  font-weight: 600;
}

.token-value {
  display: block;
  padding: 16px;
  color: #0f172a;
  font-family: var(--ag-mono);
  font-size: 13px;
  font-weight: 500;
  line-height: 1.8;
  letter-spacing: 0.01em;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  word-break: break-all;
}

.token-box.is-expired .token-value {
  color: #94a3b8;
}

.token-copy-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.token-copy-meta {
  color: var(--ag-muted);
  font-size: 12.5px;
}

.token-hint {
  margin: 0;
  color: #7c8aa5;
  font-size: 12px;
  line-height: 1.65;
}

.token-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 22px 0 26px;
  color: var(--ag-muted);
  font-size: 13.5px;
}

@media (max-width: 860px) {
  .overview-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 720px) {
  .overview-card {
    padding: 20px 16px;
  }

  .overview-descriptions :deep(.el-descriptions__label) {
    width: 78px;
  }

  .detail-actions {
    justify-content: flex-start;
  }

  .token-timer__right {
    align-items: flex-start;
  }

  .token-timer__value {
    font-size: 26px;
  }
}
</style>
