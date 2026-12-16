<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Coin, Connection, Key, Lock, Refresh, Right } from '@element-plus/icons-vue'
import { checkServiceHealth } from '@/api/health'
import { useAuthStore } from '@/stores/auth'
import type { ReadyState, ServiceHealthResult } from '@/types'
import { getErrorMessage } from '@/utils/error'

type HealthState = 'checking' | 'online' | 'offline'
type PillTone = 'green' | 'amber' | 'red' | 'checking'

const router = useRouter()
const authStore = useAuthStore()

const form = reactive({ apiKey: '' })
const checking = ref(false)
const connecting = ref(false)
const healthState = ref<HealthState>('checking')
const readyState = ref<ReadyState | 'checking'>('checking')
let checkSequence = 0

const healthPill = computed<{ tone: PillTone; label: string }>(() => {
  if (healthState.value === 'checking') return { tone: 'checking', label: '检测中' }
  return healthState.value === 'online'
    ? { tone: 'green', label: '在线' }
    : { tone: 'red', label: '离线' }
})

const readyPill = computed<{ tone: PillTone; label: string }>(() => {
  if (readyState.value === 'checking') return { tone: 'checking', label: '检测中' }
  if (readyState.value === 'ready') return { tone: 'amber', label: '就绪' }
  if (readyState.value === 'not_ready') return { tone: 'red', label: '未就绪' }
  return { tone: 'red', label: '离线' }
})

async function runHealthCheck(): Promise<ServiceHealthResult> {
  const sequence = ++checkSequence
  checking.value = true
  healthState.value = 'checking'
  readyState.value = 'checking'

  let result: ServiceHealthResult
  try {
    result = await checkServiceHealth()
  } catch (error) {
    const message = getErrorMessage(error)
    result = {
      healthOk: false,
      healthError: message,
      readyOk: false,
      readyState: 'offline',
      readyHttpStatus: null,
      readyError: message,
    }
  }

  if (sequence === checkSequence) {
    healthState.value = result.healthOk ? 'online' : 'offline'
    readyState.value = result.readyOk
      ? 'ready'
      : result.readyState === 'not_ready'
        ? 'not_ready'
        : 'offline'
    checking.value = false
  }

  return result
}

async function handleRecheck(): Promise<void> {
  if (checking.value) return
  const result = await runHealthCheck()
  if (!result.healthOk) {
    ElMessage.error(result.healthError ?? '无法连接后端服务，请确认后端已启动')
  } else if (result.readyState === 'not_ready') {
    ElMessage.error('后端未连上数据库')
  } else if (!result.readyOk) {
    ElMessage.error(result.readyError ?? '后端服务尚未就绪，请稍后重试')
  } else {
    ElMessage.success('服务健康检查通过')
  }
}

async function handleConnect(): Promise<void> {
  const key = form.apiKey.trim()
  if (!key) {
    ElMessage.warning('请输入 API Key')
    return
  }
  if (connecting.value) return

  connecting.value = true
  try {
    const result = await runHealthCheck()

    if (!result.healthOk) {
      ElMessage.error(result.healthError ?? '无法连接后端服务，请确认后端已启动')
      return
    }
    if (result.readyState === 'not_ready') {
      ElMessage.error('后端未连上数据库')
      return
    }
    if (!result.readyOk) {
      ElMessage.error(result.readyError ?? '后端服务尚未就绪，请稍后重试')
      return
    }

    try {
      authStore.setApiKey(key)
    } catch {
      ElMessage.error('无法写入浏览器本地存储，API Key 保存失败')
      return
    }

    ElMessage.success('连接成功')
    await router.replace('/tasks')
  } finally {
    connecting.value = false
  }
}

onMounted(() => {
  void runHealthCheck()
})
</script>

<template>
  <div class="login-page">
    <div class="login-shell">
      <section class="login-hero">
        <div class="login-brand">
          <span class="login-brand__mark">
            <el-icon :size="22"><Lock /></el-icon>
          </span>
          <div class="login-brand__text">
            <strong>AgentGuard</strong>
            <span>Runtime Security Gateway</span>
          </div>
        </div>

        <span class="hero-badge">AI Agent 运行时权限网关</span>
        <h1 class="hero-title">
          Agent 的每一次工具调用，<br />
          <span>都先经过权限网关。</span>
        </h1>
        <p class="hero-copy">
          任务创建时由服务端固化授权快照，短期任务令牌约束 MCP 访问边界，所有 allow / deny
          决策按时间顺序写入审计时间线。
        </p>

        <ul class="hero-points">
          <li class="hero-point">
            <span class="hero-point__icon">
              <el-icon :size="17"><Lock /></el-icon>
            </span>
            <div>
              <strong>服务端授权快照</strong>
              <p>权限由后端模板生成并锁定，任务提交时无法自定义或篡改。</p>
            </div>
          </li>
          <li class="hero-point">
            <span class="hero-point__icon">
              <el-icon :size="17"><Connection /></el-icon>
            </span>
            <div>
              <strong>短期任务令牌</strong>
              <p>按需签发任务级 JWT，仅用于展示与复制给 MCP 客户端。</p>
            </div>
          </li>
          <li class="hero-point">
            <span class="hero-point__icon">
              <el-icon :size="17"><Coin /></el-icon>
            </span>
            <div>
              <strong>可追溯审计时间线</strong>
              <p>每次调用决策、原因码与原始 payload 都可回看。</p>
            </div>
          </li>
        </ul>

        <p class="hero-foot">Control Plane Console · FastAPI + MCP Security Gateway</p>
      </section>

      <section class="login-panel">
        <div class="login-card">
          <div class="login-card__head">
            <p class="eyebrow">CONNECT</p>
            <h2>连接控制台</h2>
            <p>输入后端签发的 API Key，连接成功后进入“我的任务”。</p>
          </div>

          <div class="service-panel" aria-live="polite">
            <div class="service-panel__head">
              <span class="service-panel__title">服务状态</span>
              <el-button
                link
                type="primary"
                size="small"
                :loading="checking"
                :disabled="connecting"
                @click="handleRecheck"
              >
                <el-icon v-if="!checking"><Refresh /></el-icon>
                <span>重新检测</span>
              </el-button>
            </div>

            <div class="service-row">
              <span class="service-row__name">
                <span class="service-row__dot" aria-hidden="true" />
                <span>控制面</span>
                <code>/healthz</code>
              </span>
              <span class="status-pill" :class="`status-pill--${healthPill.tone}`">
                <span class="status-pill__dot" aria-hidden="true" />
                {{ healthPill.label }}
              </span>
            </div>

            <div class="service-row">
              <span class="service-row__name">
                <span class="service-row__dot" aria-hidden="true" />
                <span>数据库</span>
                <code>/readyz</code>
              </span>
              <span class="status-pill" :class="`status-pill--${readyPill.tone}`">
                <span class="status-pill__dot" aria-hidden="true" />
                {{ readyPill.label }}
              </span>
            </div>
          </div>

          <el-form class="login-form" label-position="top" @submit.prevent="handleConnect">
            <el-form-item label="API Key" class="login-form__item">
              <el-input
                v-model="form.apiKey"
                type="password"
                show-password
                size="large"
                placeholder="粘贴后端签发的 API Key"
                autocomplete="off"
                :disabled="connecting"
                @keyup.enter="handleConnect"
              >
                <template #prefix>
                  <el-icon><Key /></el-icon>
                </template>
              </el-input>
            </el-form-item>

            <el-button
              type="primary"
              size="large"
              class="connect-btn"
              :loading="connecting"
              @click="handleConnect"
            >
              <span>{{ connecting ? '正在检测服务…' : '连接' }}</span>
              <el-icon v-if="!connecting" class="connect-btn__icon"><Right /></el-icon>
            </el-button>
          </el-form>

          <p class="login-note">
            <el-icon :size="14"><Lock /></el-icon>
            <span>
              API Key 仅保存在当前浏览器的 localStorage 中，请求通过同源代理附加
              <code>X-API-Key</code> 请求头，不直接跨域访问后端。
            </span>
          </p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 36px 20px;
  overflow: hidden;
  background:
    radial-gradient(1000px 560px at 4% -12%, #e3ecff 0%, transparent 58%),
    radial-gradient(900px 520px at 102% 112%, #dcf3ef 0%, transparent 56%),
    #f3f5f9;
}

.login-page::before {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(100, 116, 139, 0.06) 1px, transparent 1px),
    linear-gradient(90deg, rgba(100, 116, 139, 0.06) 1px, transparent 1px);
  background-size: 48px 48px;
  content: '';
  mask-image: radial-gradient(circle at 50% 45%, #000 0%, transparent 72%);
  pointer-events: none;
}

.login-shell {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
  width: 100%;
  max-width: 1120px;
  overflow: hidden;
  border: 1px solid rgba(226, 232, 240, 0.9);
  border-radius: 26px;
  background: #fff;
  box-shadow:
    0 42px 90px -46px rgba(15, 23, 42, 0.42),
    0 2px 8px rgba(15, 23, 42, 0.04);
}

.login-hero {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 44px 46px 38px;
  overflow: hidden;
  background: linear-gradient(152deg, #0a1735 0%, #102857 50%, #0d3a49 100%);
  color: #e2e8f0;
}

.login-hero::before {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(148, 163, 184, 0.09) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148, 163, 184, 0.09) 1px, transparent 1px);
  background-size: 44px 44px;
  content: '';
  mask-image: radial-gradient(circle at 28% 22%, #000 0%, transparent 76%);
  pointer-events: none;
}

.login-hero::after {
  position: absolute;
  top: -150px;
  right: -140px;
  width: 400px;
  height: 400px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(59, 130, 246, 0.55) 0%, transparent 68%);
  content: '';
  filter: blur(10px);
  pointer-events: none;
}

.login-hero > * {
  position: relative;
  z-index: 1;
}

.login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 44px;
}

.login-brand__mark {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 12px;
  background: linear-gradient(135deg, #2f6bff 0%, #1d4ed8 55%, #0d9488 100%);
  color: #fff;
  box-shadow: 0 10px 24px rgba(2, 8, 23, 0.4);
}

.login-brand__text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.login-brand__text strong {
  color: #fff;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.login-brand__text span {
  margin-top: 3px;
  color: #93c5fd;
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.hero-badge {
  align-self: flex-start;
  margin-bottom: 18px;
  padding: 5px 12px;
  border: 1px solid rgba(147, 197, 253, 0.28);
  border-radius: 999px;
  background: rgba(37, 99, 235, 0.18);
  color: #bfdbfe;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.hero-title {
  margin: 0 0 16px;
  color: #fff;
  font-size: clamp(28px, 3.3vw, 40px);
  font-weight: 700;
  letter-spacing: -0.035em;
  line-height: 1.26;
}

.hero-title span {
  background: linear-gradient(92deg, #7dd3fc 0%, #5eead4 100%);
  background-clip: text;
  -webkit-background-clip: text;
  color: transparent;
}

.hero-copy {
  max-width: 460px;
  margin: 0 0 32px;
  color: #a9bad4;
  font-size: 14px;
  line-height: 1.75;
}

.hero-points {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.hero-point {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 13px 14px;
  border: 1px solid rgba(148, 163, 184, 0.16);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.045);
}

.hero-point__icon {
  display: grid;
  place-items: center;
  flex: none;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: rgba(59, 130, 246, 0.2);
  color: #93c5fd;
}

.hero-point strong {
  display: block;
  margin-bottom: 2px;
  color: #f1f5f9;
  font-size: 14px;
  font-weight: 600;
}

.hero-point p {
  margin: 0;
  color: #94a3b8;
  font-size: 12.5px;
  line-height: 1.6;
}

.hero-foot {
  margin: auto 0 0;
  padding-top: 28px;
  color: #64748b;
  font-family: var(--ag-mono);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.login-panel {
  display: flex;
  align-items: center;
  padding: 46px 42px;
  background: #fff;
}

.login-card {
  width: 100%;
}

.login-card__head {
  margin-bottom: 22px;
}

.login-card__head h2 {
  margin: 0 0 8px;
  color: var(--ag-ink);
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.03em;
}

.login-card__head p:last-child {
  margin: 0;
  color: var(--ag-muted);
  font-size: 13.5px;
  line-height: 1.65;
}

.service-panel {
  margin-bottom: 24px;
  padding: 14px 16px;
  border: 1px solid var(--ag-border);
  border-radius: 14px;
  background: #f8fafc;
}

.service-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.service-panel__title {
  color: #475569;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.service-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
}

.service-row + .service-row {
  border-top: 1px dashed #e2e8f0;
}

.service-row__name {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: #334155;
  font-size: 13.5px;
  font-weight: 500;
}

.service-row__dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #94a3b8;
}

.service-row__name code {
  padding: 2px 6px;
  border-radius: 5px;
  background: #eef2f7;
  color: #64748b;
  font-size: 11.5px;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 4px 11px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
  white-space: nowrap;
}

.status-pill__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}

.status-pill--green {
  border-color: #bbf7d0;
  background: #f0fdf4;
  color: #15803d;
}

.status-pill--green .status-pill__dot {
  background: #22c55e;
  box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.15);
}

.status-pill--amber {
  border-color: #fde68a;
  background: #fffbeb;
  color: #b45309;
}

.status-pill--amber .status-pill__dot {
  background: #f59e0b;
  box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.16);
}

.status-pill--red {
  border-color: #fecaca;
  background: #fef2f2;
  color: #b91c1c;
}

.status-pill--red .status-pill__dot {
  background: #ef4444;
  box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.14);
}

.status-pill--checking {
  border-color: #e2e8f0;
  background: #f1f5f9;
  color: #475569;
}

.status-pill--checking .status-pill__dot {
  background: #64748b;
  animation: login-blink 1s ease-in-out infinite;
}

.login-form__item {
  margin-bottom: 18px;
}

.login-form :deep(.el-form-item__label) {
  margin-bottom: 6px;
  line-height: 1.4;
}

.login-form :deep(.el-input__wrapper) {
  border-radius: 11px;
}

.connect-btn {
  display: flex;
  width: 100%;
  height: 46px;
  border-radius: 12px;
  font-size: 15px;
}

.connect-btn__icon {
  margin-left: 5px;
}

.login-note {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin: 18px 0 0;
  color: #7c8aa5;
  font-size: 12px;
  line-height: 1.65;
}

.login-note .el-icon {
  flex: none;
  margin-top: 2px;
}

.login-note code {
  padding: 1px 5px;
  border-radius: 4px;
  background: #f1f5f9;
  color: #475569;
  font-size: 11px;
}

@keyframes login-blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

@media (max-width: 920px) {
  .login-shell {
    grid-template-columns: 1fr;
    max-width: 520px;
  }

  .login-hero {
    padding: 28px 28px 26px;
  }

  .login-brand {
    margin-bottom: 24px;
  }

  .hero-title {
    margin-bottom: 10px;
    font-size: 26px;
  }

  .hero-copy {
    margin-bottom: 0;
    font-size: 13px;
  }

  .hero-points,
  .hero-foot {
    display: none;
  }

  .login-panel {
    padding: 28px;
  }
}

@media (max-width: 520px) {
  .login-page {
    align-items: flex-start;
    padding: 14px;
  }

  .login-shell {
    border-radius: 20px;
  }

  .login-hero {
    padding: 24px 20px 22px;
  }

  .login-panel {
    padding: 24px 20px 26px;
  }

  .login-card__head h2 {
    font-size: 23px;
  }
}
</style>
