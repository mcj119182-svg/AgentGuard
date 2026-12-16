<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowDown, Lock } from '@element-plus/icons-vue'
import type { AuthorizationSnapshot } from '@/types'

type PermissionTone = 'blue' | 'amber' | 'teal' | 'violet'

interface PermissionGroup {
  key: string
  title: string
  field: string
  description: string
  values: string[]
  tone: PermissionTone
  emptyText: string
}

const props = defineProps<{
  authorization: AuthorizationSnapshot
}>()

const showRawScope = ref(false)

const groups = computed<PermissionGroup[]>(() => [
  {
    key: 'tools',
    title: '允许的工具',
    field: 'allowed_tools',
    description: 'Agent 可通过网关调用的工具',
    values: props.authorization.allowed_tools ?? [],
    tone: 'blue',
    emptyText: '未授权任何工具',
  },
  {
    key: 'paths',
    title: '允许的路径',
    field: 'allowed_paths',
    description: '文件读取允许访问的路径范围',
    values: props.authorization.allowed_paths ?? [],
    tone: 'amber',
    emptyText: '未授权任何路径',
  },
  {
    key: 'actions',
    title: '允许的动作',
    field: 'allowed_actions',
    description: '工具调用中允许执行的动作',
    values: props.authorization.allowed_actions ?? [],
    tone: 'teal',
    emptyText: '未授权任何动作',
  },
  {
    key: 'recipients',
    title: '允许的收件人',
    field: 'allowed_recipients',
    description: '允许发送邮件的收件人范围',
    values: props.authorization.allowed_recipients ?? [],
    tone: 'violet',
    emptyText: '未授权任何收件人',
  },
])

const dataScopeEntries = computed(() => Object.entries(props.authorization.data_scope ?? {}))
const rawScopeJson = computed(() => JSON.stringify(props.authorization.data_scope ?? {}, null, 2))

function formatScopeValue(value: unknown): string {
  if (value === null) return 'null'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value)
}
</script>

<template>
  <section class="ag-card snapshot-card" aria-labelledby="snapshot-title">
    <div class="snapshot-head">
      <div class="snapshot-head__main">
        <span class="snapshot-icon">
          <el-icon :size="22"><Lock /></el-icon>
        </span>
        <div>
          <p class="eyebrow eyebrow--accent">AUTHORIZATION SNAPSHOT</p>
          <h2 id="snapshot-title" class="section-title">授权快照</h2>
        </div>
      </div>
      <el-tag class="issued-tag" type="success" effect="plain" round>
        <span class="issued-dot" aria-hidden="true" />
        服务端签发 · 只读
      </el-tag>
    </div>

    <p class="snapshot-note">
      权限由后端在任务创建时按模板生成并锁定，<strong>不是用户填写的</strong>，提交任务时无法自定义或修改。
    </p>

    <div class="snapshot-meta">
      <div class="meta-chip">
        <span class="meta-chip__label">模板</span>
        <code class="meta-chip__value">{{ authorization.template_id }}</code>
      </div>
      <div class="meta-chip meta-chip--wide">
        <span class="meta-chip__label">模板版本</span>
        <code class="meta-chip__value meta-chip__version">{{ authorization.template_version }}</code>
      </div>
      <div class="meta-chip">
        <span class="meta-chip__label">调用上限</span>
        <strong class="meta-chip__value">{{ authorization.max_tool_calls }} 次</strong>
      </div>
    </div>

    <div class="permission-grid">
      <article
        v-for="group in groups"
        :key="group.key"
        class="permission-group"
        :class="`permission-group--${group.tone}`"
      >
        <header class="permission-group__head">
          <div class="permission-group__heading">
            <h3>{{ group.title }}</h3>
            <code>{{ group.field }}</code>
          </div>
          <span class="permission-group__count" :aria-label="`${group.values.length} 项`">
            {{ group.values.length }}
          </span>
        </header>
        <p class="permission-group__desc">{{ group.description }}</p>

        <div v-if="group.values.length" class="tag-list">
          <el-tag v-for="item in group.values" :key="item" round class="perm-tag">
            <span class="perm-tag__dot" aria-hidden="true" />
            <span>{{ item }}</span>
          </el-tag>
        </div>
        <p v-else class="empty-value">{{ group.emptyText }}</p>
      </article>
    </div>

    <div class="scope-panel">
      <div class="scope-panel__head">
        <div class="scope-panel__heading">
          <h3>数据字段范围</h3>
          <code>data_scope</code>
        </div>
        <el-button
          link
          type="primary"
          size="small"
          class="raw-toggle"
          :aria-expanded="showRawScope"
          @click="showRawScope = !showRawScope"
        >
          <span>{{ showRawScope ? '收起原始 JSON' : '查看原始 JSON' }}</span>
          <el-icon class="raw-toggle__icon" :class="{ 'is-open': showRawScope }">
            <ArrowDown />
          </el-icon>
        </el-button>
      </div>

      <el-descriptions
        v-if="dataScopeEntries.length"
        :column="1"
        border
        size="small"
        class="scope-descriptions"
      >
        <el-descriptions-item
          v-for="[scopeKey, scopeValue] in dataScopeEntries"
          :key="scopeKey"
          :label="scopeKey"
        >
          <template v-if="Array.isArray(scopeValue)">
            <div v-if="scopeValue.length" class="scope-tags">
              <el-tag
                v-for="(item, index) in scopeValue"
                :key="`${scopeKey}-${index}`"
                size="small"
                effect="plain"
                round
                class="scope-tag"
              >
                {{ formatScopeValue(item) }}
              </el-tag>
            </div>
            <span v-else class="empty-value">空 · 未授权任何字段</span>
          </template>
          <code v-else class="scope-scalar">{{ formatScopeValue(scopeValue) }}</code>
        </el-descriptions-item>
      </el-descriptions>
      <p v-else class="empty-value scope-empty">data_scope 为空 · 未声明字段级数据范围</p>

      <el-collapse-transition>
        <pre v-show="showRawScope" class="raw-json">{{ rawScopeJson }}</pre>
      </el-collapse-transition>
    </div>
  </section>
</template>

<style scoped>
.snapshot-card {
  position: relative;
  padding: 26px 26px 24px;
  overflow: hidden;
  border-color: #c7d8fb;
  background: linear-gradient(180deg, #f7faff 0%, #ffffff 46%);
}

.snapshot-card::before {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  height: 4px;
  background: linear-gradient(90deg, #2457d6 0%, #3b82f6 46%, #0d9488 100%);
  content: '';
}

.snapshot-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.snapshot-head__main {
  display: flex;
  align-items: center;
  gap: 14px;
}

.snapshot-icon {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  flex: none;
  border-radius: 14px;
  background: linear-gradient(135deg, #1e46b8 0%, #2563eb 58%, #0f8f83 100%);
  color: #fff;
  box-shadow: 0 12px 24px -10px rgba(37, 99, 235, 0.6);
}

.issued-tag {
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}

.issued-tag :deep(.el-tag__content) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.issued-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #22c55e;
  box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.14);
}

.snapshot-note {
  margin: 14px 0 0;
  color: #52617a;
  font-size: 13.5px;
  line-height: 1.7;
}

.snapshot-note strong {
  color: #1e3a8a;
  font-weight: 600;
}

.snapshot-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 18px;
}

.meta-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  padding: 7px 11px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.86);
}

.meta-chip--wide {
  flex: 1 1 320px;
  min-width: 0;
}

.meta-chip__label {
  flex: none;
  color: #7c8aa5;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  white-space: nowrap;
}

.meta-chip__value {
  min-width: 0;
  color: #1e293b;
  font-size: 12.5px;
  font-weight: 600;
}

.meta-chip__version {
  overflow-wrap: anywhere;
  word-break: break-all;
  line-height: 1.5;
}

.permission-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 20px;
}

.permission-group {
  --tone: #2563eb;
  --tone-bg: #eff6ff;
  --tone-border: #bfdbfe;
  position: relative;
  padding: 15px 16px 16px;
  overflow: hidden;
  border: 1px solid #e5eaf2;
  border-radius: 14px;
  background: #fbfcfe;
}

.permission-group::before {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 3px;
  background: var(--tone);
  content: '';
}

.permission-group--amber {
  --tone: #b45309;
  --tone-bg: #fffbeb;
  --tone-border: #fde68a;
}

.permission-group--teal {
  --tone: #0f766e;
  --tone-bg: #f0fdfa;
  --tone-border: #99f6e4;
}

.permission-group--violet {
  --tone: #6d28d9;
  --tone-bg: #f5f3ff;
  --tone-border: #ddd6fe;
}

.permission-group__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.permission-group__heading {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}

.permission-group__heading h3 {
  margin: 0;
  color: var(--ag-ink);
  font-size: 14px;
  font-weight: 700;
}

.permission-group__heading code {
  color: var(--ag-subtle);
  font-size: 11px;
}

.permission-group__count {
  display: inline-grid;
  place-items: center;
  min-width: 24px;
  height: 24px;
  padding: 0 7px;
  flex: none;
  border-radius: 8px;
  background: var(--tone-bg);
  color: var(--tone);
  font-family: var(--ag-mono);
  font-size: 12px;
  font-weight: 700;
}

.permission-group__desc {
  margin: 3px 0 11px;
  color: var(--ag-muted);
  font-size: 12px;
  line-height: 1.5;
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.perm-tag {
  height: auto;
  min-height: 28px;
  max-width: 100%;
  padding: 4px 11px;
  border-color: var(--tone-border) !important;
  border-radius: 999px;
  background: var(--tone-bg) !important;
  color: var(--tone) !important;
  font-family: var(--ag-mono);
  font-size: 12px;
  font-weight: 600;
}

.perm-tag :deep(.el-tag__content) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  line-height: 1.45;
  text-align: left;
  white-space: normal;
  overflow-wrap: anywhere;
}

.perm-tag__dot {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 50%;
  background: var(--tone);
}

.scope-panel {
  margin-top: 16px;
  padding: 16px 16px 14px;
  border: 1px solid #e5eaf2;
  border-radius: 14px;
  background: #fbfcfe;
}

.scope-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 11px;
}

.scope-panel__heading {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.scope-panel__heading h3 {
  margin: 0;
  color: var(--ag-ink);
  font-size: 14px;
  font-weight: 700;
}

.scope-panel__heading code {
  padding: 2px 6px;
  border-radius: 5px;
  background: #eef2f7;
  color: #64748b;
  font-size: 11px;
}

.raw-toggle {
  font-size: 12px;
  font-weight: 600;
}

.raw-toggle__icon {
  margin-left: 3px;
  transition: transform 0.2s ease;
}

.raw-toggle__icon.is-open {
  transform: rotate(180deg);
}

.scope-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.scope-tag {
  height: 24px;
  padding: 0 8px;
  border-color: #cbd5e1 !important;
  background: #fff !important;
  color: #475569 !important;
  font-family: var(--ag-mono);
  font-size: 11.5px;
  font-weight: 500;
}

.scope-descriptions :deep(.el-descriptions__cell) {
  padding: 9px 14px !important;
  font-size: 13px;
  vertical-align: top;
}

.scope-descriptions :deep(.el-descriptions__label) {
  width: 150px;
  background: #f4f7fb !important;
  color: #475569 !important;
  font-family: var(--ag-mono);
  font-size: 12px;
  font-weight: 600;
}

.scope-descriptions :deep(.el-descriptions__content) {
  background: #fff !important;
  color: var(--ag-text);
}

.scope-scalar {
  color: #334155;
  font-size: 12px;
  word-break: break-word;
}

.scope-empty {
  padding: 6px 0;
}

.scope-panel .raw-json {
  margin-top: 12px;
}

@media (max-width: 760px) {
  .snapshot-card {
    padding: 22px 16px 18px;
  }

  .permission-grid {
    grid-template-columns: 1fr;
  }

  .scope-descriptions :deep(.el-descriptions__label) {
    width: 110px;
  }
}
</style>
