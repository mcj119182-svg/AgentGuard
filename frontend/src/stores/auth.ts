import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { STORAGE_KEYS, readStorageItem, removeStorageItem, writeStorageItem } from '@/utils/storage'

function readInitialApiKey(): string {
  return (readStorageItem(STORAGE_KEYS.apiKey) ?? '').trim()
}

export const useAuthStore = defineStore('auth', () => {
  const apiKey = ref<string>(readInitialApiKey())
  const isAuthenticated = computed(() => apiKey.value.length > 0)

  function setApiKey(key: string): void {
    const normalized = key.trim()
    if (!normalized) {
      clearApiKey()
      return
    }
    writeStorageItem(STORAGE_KEYS.apiKey, normalized)
    apiKey.value = normalized
  }

  function clearApiKey(): void {
    apiKey.value = ''
    removeStorageItem(STORAGE_KEYS.apiKey)
  }

  return { apiKey, isAuthenticated, setApiKey, clearApiKey }
})
