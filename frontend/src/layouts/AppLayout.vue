<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { Lock, SwitchButton, Tickets } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const isTasksActive = computed(() => route.path.startsWith('/tasks'))

async function handleSwitchKey(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '将清除当前浏览器保存的 API Key，本地任务记录会保留。',
      '更换 API Key',
      {
        confirmButtonText: '更换 Key',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }

  authStore.clearApiKey()
  await router.replace('/login')
}
</script>

<template>
  <div class="app-shell">
    <header class="app-header">
      <div class="app-header__inner">
        <router-link to="/tasks" class="brand" aria-label="AgentGuard 我的任务">
          <span class="brand__mark">
            <el-icon :size="19"><Lock /></el-icon>
          </span>
          <span class="brand__text">
            <strong>AgentGuard</strong>
            <small>运行时权限网关</small>
          </span>
        </router-link>

        <nav class="app-nav" aria-label="主导航">
          <router-link
            to="/tasks"
            class="app-nav__item"
            :class="{ 'is-active': isTasksActive }"
            :aria-current="isTasksActive ? 'page' : undefined"
          >
            <el-icon :size="16"><Tickets /></el-icon>
            <span>我的任务</span>
          </router-link>
        </nav>

        <div class="app-header__right">
          <span class="key-chip" title="当前浏览器已保存 API Key">
            <span class="key-chip__dot" aria-hidden="true" />
            <span>API Key 已连接</span>
          </span>
          <el-button text class="switch-key-btn" @click="handleSwitchKey">
            <el-icon :size="15"><SwitchButton /></el-icon>
            <span>更换 Key</span>
          </el-button>
        </div>
      </div>
    </header>

    <main class="app-main">
      <router-view />
    </main>
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.app-header {
  position: sticky;
  top: 0;
  z-index: 30;
  border-bottom: 1px solid rgba(226, 232, 240, 0.9);
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(14px);
}

.app-header__inner {
  display: flex;
  align-items: center;
  gap: 28px;
  width: 100%;
  max-width: 1240px;
  height: 68px;
  margin: 0 auto;
  padding: 0 28px;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 11px;
  border-radius: 12px;
  flex: none;
}

.brand__mark {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 11px;
  background: linear-gradient(135deg, #1f4bc4 0%, #2563eb 55%, #0d9488 100%);
  color: #fff;
  box-shadow: 0 7px 16px rgba(37, 99, 235, 0.24);
}

.brand__text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}

.brand__text strong {
  color: var(--ag-ink);
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.025em;
}

.brand__text small {
  margin-top: 3px;
  color: var(--ag-muted);
  font-size: 11px;
  letter-spacing: 0.04em;
}

.app-nav {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-left: 6px;
}

.app-nav__item {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 38px;
  padding: 0 14px;
  border-radius: 10px;
  color: var(--ag-muted);
  font-size: 14px;
  font-weight: 500;
  transition:
    color 0.18s ease,
    background-color 0.18s ease;
}

.app-nav__item:hover {
  background: #f1f5f9;
  color: var(--ag-ink);
}

.app-nav__item.is-active {
  background: var(--ag-primary-50);
  color: var(--ag-primary);
  font-weight: 600;
}

.app-header__right {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.key-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 30px;
  padding: 0 11px;
  border: 1px solid #bbf7d0;
  border-radius: 999px;
  background: #f0fdf4;
  color: #166534;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

.key-chip__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #22c55e;
  box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.15);
}

.switch-key-btn {
  color: var(--ag-muted) !important;
  font-weight: 500 !important;
}

.app-main {
  flex: 1;
  width: 100%;
  max-width: 1240px;
  margin: 0 auto;
  padding: 30px 28px 56px;
}

@media (max-width: 760px) {
  .app-header__inner {
    gap: 14px;
    height: 62px;
    padding: 0 16px;
  }

  .brand__text small {
    display: none;
  }

  .app-nav {
    margin-left: 0;
  }

  .app-main {
    padding: 22px 16px 40px;
  }
}

@media (max-width: 600px) {
  .key-chip {
    display: none;
  }

  .brand__text strong {
    font-size: 16px;
  }

  .app-nav__item {
    padding: 0 10px;
  }
}
</style>
