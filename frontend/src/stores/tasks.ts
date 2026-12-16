import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import type { LocalTaskRecord } from '@/types'
import { STORAGE_KEYS, readStorageItem, writeStorageItem } from '@/utils/storage'

function isLocalTaskRecord(value: unknown): value is LocalTaskRecord {
  if (!value || typeof value !== 'object') return false
  const record = value as Record<string, unknown>
  return (
    typeof record.id === 'string' &&
    typeof record.template_id === 'string' &&
    typeof record.goal === 'string' &&
    typeof record.created_at === 'string'
  )
}

function loadLocalTasks(): LocalTaskRecord[] {
  const raw = readStorageItem(STORAGE_KEYS.localTasks)
  if (!raw) return []

  try {
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter(isLocalTaskRecord).map(({ id, template_id, goal, created_at }) => ({
      id,
      template_id,
      goal,
      created_at,
    }))
  } catch {
    return []
  }
}

export const useTaskStore = defineStore('tasks', () => {
  const localTasks = ref<LocalTaskRecord[]>(loadLocalTasks())
  const tasksNewestFirst = computed(() => [...localTasks.value].reverse())
  const total = computed(() => localTasks.value.length)

  function persist(next: LocalTaskRecord[]): void {
    writeStorageItem(STORAGE_KEYS.localTasks, JSON.stringify(next))
  }

  function addTask(record: LocalTaskRecord): void {
    const normalized: LocalTaskRecord = {
      id: record.id,
      template_id: record.template_id,
      goal: record.goal,
      created_at: record.created_at,
    }
    const next = [...localTasks.value.filter((task) => task.id !== normalized.id), normalized]
    persist(next)
    localTasks.value = next
  }

  function removeTask(id: string): void {
    const next = localTasks.value.filter((task) => task.id !== id)
    if (next.length === localTasks.value.length) return
    persist(next)
    localTasks.value = next
  }

  function syncFromStorage(): void {
    localTasks.value = loadLocalTasks()
  }

  return { localTasks, tasksNewestFirst, total, addTask, removeTask, syncFromStorage }
})
