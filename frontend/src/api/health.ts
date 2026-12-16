import http from './http'
import type { HealthResponse, ReadyResponse, ServiceHealthResult } from '@/types'
import { getErrorMessage } from '@/utils/error'

export async function checkServiceHealth(): Promise<ServiceHealthResult> {
  const [healthResult, readyResult] = await Promise.allSettled([
    http.get<HealthResponse>('/healthz', {
      skipErrorToast: true,
      timeout: 5000,
    }),
    http.get<ReadyResponse>('/readyz', {
      skipErrorToast: true,
      timeout: 5000,
      validateStatus: (status) => status === 200 || status === 503,
    }),
  ])

  let healthOk = false
  let healthError: string | null = null
  if (healthResult.status === 'fulfilled') {
    healthOk = healthResult.value.status === 200 && healthResult.value.data?.status === 'ok'
    if (!healthOk) {
      healthError = `健康检查返回异常响应 [HTTP_${healthResult.value.status}]`
    }
  } else {
    healthError = getErrorMessage(healthResult.reason)
  }

  let readyOk = false
  let readyState: ServiceHealthResult['readyState'] = 'offline'
  let readyHttpStatus: number | null = null
  let readyError: string | null = null
  if (readyResult.status === 'fulfilled') {
    const { status, data } = readyResult.value
    readyHttpStatus = status
    if (status === 200 && data?.status === 'ready') {
      readyOk = true
      readyState = 'ready'
    } else if (status === 503 || data?.status === 'not_ready') {
      readyState = 'not_ready'
      readyError = '后端未连上数据库'
    } else {
      readyState = 'offline'
      readyError = `数据库就绪检查返回异常响应 [HTTP_${status}]`
    }
  } else {
    readyError = getErrorMessage(readyResult.reason)
  }

  return {
    healthOk,
    healthError,
    readyOk,
    readyState,
    readyHttpStatus,
    readyError,
  }
}
