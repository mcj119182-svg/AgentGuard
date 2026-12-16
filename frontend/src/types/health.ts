export interface HealthResponse {
  status: string
}

export interface ReadyResponse {
  status: string
}

export type ReadyState = 'ready' | 'not_ready' | 'offline'

export interface ServiceHealthResult {
  healthOk: boolean
  healthError: string | null
  readyOk: boolean
  readyState: ReadyState
  readyHttpStatus: number | null
  readyError: string | null
}
