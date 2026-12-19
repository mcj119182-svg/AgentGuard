<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { Delete, InfoFilled, Plus, Refresh, Tickets, View } from '@element-plus/icons-vue'
import { createTask, getTask } from '@/api/tasks'
import StatusTag from '@/components/StatusTag.vue'
import { TASK_TEMPLATES, getTemplateOption } from '@/constants/templates'
import { useTaskStore } from '@/stores/tasks'
import type { LocalTaskRecord, TaskStatus } from '@/types'
import { getErrorMessage } from '@/utils/error'
import { formatDateTime, summarizeText } from '@/utils/format'

interface RowStatusState {
  status: TaskStatus | null
  error: string | null
}

const router = useRouter()
const taskStore = useTaskStore()

const rows = computed(() => taskStore.tasksNewestFirst)
const statusById = ref<Record<string, RowStatusState>>({})
const syncing = ref(false)
let syncSequence = 0
let disposed = false
let statusPollTimer: number | null = null
const STATUS_POLL_INTERVAL_MS = 2000

const createVisible = ref(false)
const submitting = ref(false)
const createError = ref('')
const formRef = ref<FormInstance>()
const form = reactive({
  goal: '',
  template_id: '',
})

const rules: FormRules<typeof form> = {
  goal: [
    { required: true, message: '请输入任务目标', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        if (typeof value !== 'string' || value.trim().length === 0) {
          callback(new Error('任务目标不能为空'))
          return
        }
        if (value.length > 4000) {
          callback(new Error('任务目标不能超过 4000 个字符'))
          return
        }
        callback()
      },
      trigger: ['blur', 'change'],
    },
  ],
  template_id: [{ required: true, message: '请选择授权模板', trigger: 'change' }],
}

const selectedTemplate = computed(() => getTemplateOption(form.template_id))

function statusFor(id: string): RowStatusState | null {
  return statusById.value[id] ?? null
}

function templateName(templateId: string): string {
  return getTemplateOption(templateId)?.name ?? ''
}

function shortId(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id
}

function goalSummary(goal: string): string {
  return summarizeText(goal, 120)
}

function isLongGoal(goal: string): boolean {
  return goal.replace(/\s+/g, ' ').trim().length > 40
}

function hasPendingTask(): boolean {
  return taskStore.localTasks.some((task) => {
    const state = statusById.value[task.id]
    return !state || state.status === 'queued' || state.status === 'running'
  })
}

function startStatusPolling(): void {
  if (statusPollTimer !== null) return
  statusPollTimer = window.setInterval(() => {
    if (disposed || document.hidden || syncing.value) return
    if (hasPendingTask()) {
      void syncStatuses()
    }
  }, STATUS_POLL_INTERVAL_MS)
}

async function syncStatuses(): Promise<void> {
  const sequence = ++syncSequence
  const ids = taskStore.localTasks.map((task) => task.id)
  if (!ids.length) {
    if (sequence === syncSequence) {
      statusById.value = {}
      syncing.value = false
    }
    return
  }

  syncing.value = true
  const results = await Promise.all(
    ids.map(async (id) => {
      try {
        const detail = await getTask(id, { silent: true })
        return { id, state: { status: detail.status, error: null } as RowStatusState }
      } catch (error) {
        return { id, state: { status: null, error: getErrorMessage(error) } as RowStatusState }
      }
    }),
  )

  if (disposed || sequence !== syncSequence) return

  const fetchedById = new Map(results.map((item) => [item.id, item.state]))
  const merged: Record<string, RowStatusState> = {}
  for (const task of taskStore.localTasks) {
    const fetched = fetchedById.get(task.id)
    if (fetched) {
      merged[task.id] = fetched
    } else if (statusById.value[task.id]) {
      merged[task.id] = statusById.value[task.id]
    }
  }
  statusById.value = merged
  syncing.value = false
}

function openCreateDialog(): void {
  form.goal = ''
  form.template_id = ''
  createError.value = ''
  createVisible.value = true
}

function handleDialogClosed(): void {
  formRef.value?.clearValidate()
  form.goal = ''
  form.template_id = ''
  createError.value = ''
}

function handleCreateBeforeClose(done: () => void): void {
  if (submitting.value) return
  done()
}

async function handleCreateSubmit(): Promise<void> {
  if (!formRef.value || submitting.value) return

  try {
    await formRef.value.validate()
  } catch {
    return
  }

  const goal = form.goal.trim()
  submitting.value = true
  createError.value = ''

  try {
    const created = await createTask({ goal, template_id: form.template_id })

    try {
      taskStore.addTask({
        id: created.id,
        template_id: created.template_id,
        goal,
        created_at: created.created_at,
      })
    } catch (error) {
      ElMessage.error(
        `任务已创建（ID: ${created.id}），但本地记录保存失败：${getErrorMessage(error)}`,
      )
      createVisible.value = false
      return
    }

    statusById.value = {
      ...statusById.value,
      [created.id]: { status: created.status, error: null },
    }
    createVisible.value = false
    ElMessage.success('任务创建成功')
    startStatusPolling()
    void syncStatuses()
  } catch (error) {
    createError.value = getErrorMessage(error)
  } finally {
    submitting.value = false
  }
}

function goDetail(id: string): void {
  void router.push({ name: 'task-detail', params: { id } })
}

async function handleDelete(row: LocalTaskRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `将仅从当前浏览器移除任务「${summarizeText(row.goal, 32)}」的本地记录，不会删除后端任务与审计数据。`,
      '删除本地记录',
      {
        confirmButtonText: '删除记录',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }

  try {
    taskStore.removeTask(row.id)
    if (statusById.value[row.id]) {
      const next = { ...statusById.value }
      delete next[row.id]
      statusById.value = next
    }
    ElMessage.success('已删除本地记录')
  } catch (error) {
    ElMessage.error(`删除本地记录失败：${getErrorMessage(error)}`)
  }
}

onMounted(() => {
  startStatusPolling()
  void syncStatuses()
})

onBeforeUnmount(() => {
  disposed = true
  syncSequence += 1
  if (statusPollTimer !== null) {
    window.clearInterval(statusPollTimer)
    statusPollTimer = null
  }
})
</script>

<template>
  <div class="tasks-page">
    <div class="page-head">
      <div>
        <p class="eyebrow">TASK WORKSPACE</p>
        <h1 class="page-title">我的任务</h1>
        <p class="page-desc">
          创建任务、获取短期令牌并查看服务端下发的授权快照与审计时间线。
        </p>
      </div>
      <div class="page-actions">
        <el-button :icon="Refresh" :loading="syncing" @click="syncStatuses">刷新状态</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreateDialog">新建任务</el-button>
      </div>
    </div>

    <div class="ag-card task-list-card">
      <div class="list-toolbar">
        <div class="list-toolbar__left">
          <h2 class="section-title">本地任务记录</h2>
          <span class="list-count">{{ taskStore.total }} 条</span>
        </div>
        <p class="local-hint">
          <el-icon :size="14"><InfoFilled /></el-icon>
          <span>记录保存在当前浏览器；状态每次从后端实时读取</span>
        </p>
      </div>

      <el-table :data="rows" row-key="id" class="task-table">
        <el-table-column label="任务目标" min-width="300">
          <template #default="scope">
            <el-tooltip
              :content="scope.row.goal"
              placement="top-start"
              :disabled="!isLongGoal(scope.row.goal)"
              :show-after="200"
            >
              <div class="goal-cell">
                <p class="goal-cell__text">{{ goalSummary(scope.row.goal) }}</p>
                <span class="goal-cell__id" :title="scope.row.id">#{{ shortId(scope.row.id) }}</span>
              </div>
            </el-tooltip>
          </template>
        </el-table-column>

        <el-table-column label="授权模板" width="200">
          <template #default="scope">
            <div class="template-cell">
              <code class="template-cell__id">{{ scope.row.template_id }}</code>
              <span v-if="templateName(scope.row.template_id)" class="template-cell__name">
                {{ templateName(scope.row.template_id) }}
              </span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="创建时间" width="180">
          <template #default="scope">
            <span class="time-cell">{{ formatDateTime(scope.row.created_at) }}</span>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="172">
          <template #default="scope">
            <StatusTag
              :status="statusFor(scope.row.id)?.status ?? null"
              :error="statusFor(scope.row.id)?.error ?? null"
              :loading="syncing || !statusFor(scope.row.id)"
            />
          </template>
        </el-table-column>

        <el-table-column label="操作" width="178" fixed="right">
          <template #default="scope">
            <div class="row-actions">
              <el-button link type="primary" :icon="View" @click="goDetail(scope.row.id)">
                查看详情
              </el-button>
              <el-button link type="danger" :icon="Delete" @click="handleDelete(scope.row)">
                删除记录
              </el-button>
            </div>
          </template>
        </el-table-column>

        <template #empty>
          <div class="empty-state">
            <span class="empty-state__icon">
              <el-icon :size="26"><Tickets /></el-icon>
            </span>
            <h3>还没有任务记录</h3>
            <p>
              创建一个任务，后端会按模板生成授权快照，并记录第一条
              <code>task.created</code> 审计事件。
            </p>
            <el-button type="primary" :icon="Plus" @click="openCreateDialog">新建任务</el-button>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog
      v-model="createVisible"
      width="600px"
      top="7vh"
      :close-on-click-modal="false"
      :close-on-press-escape="!submitting"
      :before-close="handleCreateBeforeClose"
      @closed="handleDialogClosed"
    >
      <template #header>
        <div class="dialog-title">
          <span class="dialog-title__icon">
            <el-icon :size="18"><Plus /></el-icon>
          </span>
          <div>
            <h3>新建任务</h3>
            <p>创建后由服务端生成并锁定授权快照</p>
          </div>
        </div>
      </template>

      <el-alert
        v-if="createError"
        :title="createError"
        type="error"
        show-icon
        :closable="false"
        class="create-alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="handleCreateSubmit"
      >
        <el-form-item label="任务目标" prop="goal">
          <el-input
            v-model="form.goal"
            type="textarea"
            :rows="6"
            maxlength="4000"
            show-word-limit
            resize="vertical"
            placeholder="描述这个任务希望 Agent 完成的目标…"
            :disabled="submitting"
          />
        </el-form-item>

        <el-form-item label="授权模板" prop="template_id">
          <el-select
            v-model="form.template_id"
            placeholder="选择一个服务端授权模板"
            class="template-select"
            :disabled="submitting"
          >
            <el-option
              v-for="template in TASK_TEMPLATES"
              :key="template.id"
              :label="template.id"
              :value="template.id"
            >
              <div class="template-option">
                <code>{{ template.id }}</code>
                <span>{{ template.description }}</span>
              </div>
            </el-option>
          </el-select>
        </el-form-item>
      </el-form>

      <div class="template-preview" :class="{ 'is-empty': !selectedTemplate }">
        <template v-if="selectedTemplate">
          <div class="template-preview__head">
            <div class="template-preview__name">
              <span class="template-preview__eyebrow">已选模板</span>
              <strong>{{ selectedTemplate.name }}</strong>
              <code>{{ selectedTemplate.id }}</code>
            </div>
            <el-tag type="info" effect="plain" round size="small">服务端锁定</el-tag>
          </div>
          <p>{{ selectedTemplate.summary }}</p>
          <p class="template-preview__execution">{{ selectedTemplate.executionHint }}</p>
        </template>
        <p v-else class="template-preview__placeholder">
          选择模板后，这里会显示该模板的说明。实际权限由后端模板快照决定，不能通过任务请求自行填写。
        </p>
      </div>

      <template #footer>
        <el-button :disabled="submitting" @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleCreateSubmit">
          {{ submitting ? '创建中…' : '创建任务' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.task-list-card {
  overflow: hidden;
}

.list-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding: 18px 22px;
  border-bottom: 1px solid var(--ag-border);
}

.list-toolbar__left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.list-count {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 999px;
  background: #eef2f7;
  color: #64748b;
  font-size: 12px;
  font-weight: 600;
}

.local-hint {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--ag-muted);
  font-size: 12.5px;
}

.task-table {
  width: 100%;
  --el-table-border-color: transparent;
  --el-table-header-bg-color: #f8fafc;
  --el-table-row-hover-bg-color: #f8fbff;
  --el-table-tr-bg-color: #ffffff;
}

.task-table :deep(.el-table__inner-wrapper::before) {
  display: none;
}

.task-table :deep(th.el-table__cell) {
  padding: 11px 0;
  background: #f8fafc;
  color: #64748b;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.03em;
}

.task-table :deep(td.el-table__cell) {
  padding: 15px 0;
  border-bottom-color: #eef2f7;
}

.task-table :deep(.el-table__row:last-child td.el-table__cell) {
  border-bottom-color: transparent;
}

.task-table :deep(.cell) {
  padding: 0 16px;
}

.goal-cell {
  min-width: 0;
}

.goal-cell__text {
  display: -webkit-box;
  margin: 0;
  overflow: hidden;
  color: var(--ag-ink);
  font-size: 14px;
  font-weight: 500;
  line-height: 1.55;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow-wrap: anywhere;
}

.goal-cell__id {
  display: inline-block;
  margin-top: 4px;
  color: var(--ag-subtle);
  font-family: var(--ag-mono);
  font-size: 11.5px;
  letter-spacing: 0.02em;
}

.template-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}

.template-cell__id {
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--ag-primary-50);
  color: var(--ag-primary);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.55;
}

.template-cell__name {
  color: var(--ag-muted);
  font-size: 12px;
}

.time-cell {
  color: #475569;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 14px;
  white-space: nowrap;
}

.row-actions .el-button {
  height: auto;
  padding: 0;
  font-size: 13px;
  font-weight: 600;
}

.row-actions .el-button + .el-button {
  margin-left: 0;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 20px 54px;
  text-align: center;
}

.empty-state__icon {
  display: grid;
  place-items: center;
  width: 60px;
  height: 60px;
  margin-bottom: 16px;
  border-radius: 18px;
  background: linear-gradient(145deg, #eef3fd, #e7f7f4);
  color: var(--ag-primary);
}

.empty-state h3 {
  margin: 0 0 8px;
  color: var(--ag-ink);
  font-size: 17px;
  font-weight: 700;
}

.empty-state p {
  max-width: 440px;
  margin: 0 0 20px;
  color: var(--ag-muted);
  font-size: 13px;
  line-height: 1.7;
}

.empty-state code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11.5px;
}

.dialog-title {
  display: flex;
  align-items: center;
  gap: 12px;
}

.dialog-title__icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  flex: none;
  border-radius: 11px;
  background: linear-gradient(135deg, #2457d6, #0d9488);
  color: #fff;
}

.dialog-title h3 {
  margin: 0;
  color: var(--ag-ink);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.dialog-title p {
  margin: 2px 0 0;
  color: var(--ag-muted);
  font-size: 12.5px;
}

.create-alert {
  margin-bottom: 16px;
  border-radius: 10px;
}

.template-select {
  width: 100%;
}

.template-select :deep(.el-select__wrapper) {
  min-height: 40px;
  border-radius: 9px;
}

.template-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-width: 0;
}

.template-option code {
  flex: none;
  color: var(--ag-ink);
  font-size: 12.5px;
  font-weight: 600;
}

.template-option span {
  overflow: hidden;
  color: var(--ag-muted);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.template-preview {
  margin-top: 2px;
  padding: 14px 16px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #f8fafc;
}

.template-preview.is-empty {
  border-style: dashed;
}

.template-preview__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.template-preview__name {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.template-preview__eyebrow {
  color: var(--ag-subtle);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
}

.template-preview__name strong {
  color: var(--ag-ink);
  font-size: 14px;
  font-weight: 600;
}

.template-preview__name code {
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--ag-primary-50);
  color: var(--ag-primary);
  font-size: 11.5px;
  font-weight: 600;
}

.template-preview p {
  margin: 8px 0 0;
  color: var(--ag-muted);
  font-size: 12.5px;
  line-height: 1.7;
}

.template-preview .template-preview__execution {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed #dbe3ee;
  color: #475569;
}

.template-preview__placeholder {
  margin-top: 0 !important;
}

@media (max-width: 720px) {
  .list-toolbar {
    padding: 16px;
  }

  .page-actions {
    width: 100%;
  }
}
</style>
