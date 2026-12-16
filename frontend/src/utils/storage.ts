export const STORAGE_KEYS = {
  apiKey: 'agentguard.apiKey',
  localTasks: 'agentguard.localTasks',
} as const

export function readStorageItem(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

export function writeStorageItem(key: string, value: string): void {
  window.localStorage.setItem(key, value)
}

export function removeStorageItem(key: string): void {
  try {
    window.localStorage.removeItem(key)
  } catch {
    // localStorage may be unavailable (for example, blocked by browser privacy settings)
  }
}
