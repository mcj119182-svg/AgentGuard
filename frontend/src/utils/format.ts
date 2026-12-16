const pad = (value: number): string => String(value).padStart(2, '0')

/**
 * The control plane stores and returns naive UTC timestamps. A timestamp
 * without an explicit offset is interpreted as UTC, then rendered in the
 * browser's local timezone.
 */
export function parseServerTime(value: string | null | undefined): Date | null {
  if (!value) return null
  const raw = value.trim()
  if (!raw) return null

  let normalized = raw
  if (/^\d{4}-\d{2}-\d{2}$/.test(normalized)) {
    normalized = `${normalized}T00:00:00Z`
  } else if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized)) {
    normalized = `${normalized.replace(' ', 'T')}Z`
  }

  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

function formatLocalDate(date: Date): string {
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  )
}

export function formatDateTime(value: string | null | undefined): string {
  const date = parseServerTime(value)
  return date ? formatLocalDate(date) : '—'
}

export function formatEpoch(epochMs: number): string {
  if (!Number.isFinite(epochMs) || epochMs <= 0) return '—'
  return formatLocalDate(new Date(epochMs))
}

export function formatCountdown(totalSeconds: number): string {
  const safeSeconds = Math.max(0, Math.floor(totalSeconds))
  const minutes = Math.floor(safeSeconds / 60)
  const seconds = safeSeconds % 60
  return `${pad(minutes)}:${pad(seconds)}`
}

export function maskToken(token: string): string {
  if (!token) return ''
  if (token.length <= 16) return '••••••••'
  return `${token.slice(0, 8)}••••••••${token.slice(-8)}`
}

export function summarizeText(text: string, maxLength = 120): string {
  const normalized = text.replace(/\s+/g, ' ').trim()
  return normalized.length > maxLength ? `${normalized.slice(0, maxLength)}…` : normalized
}
