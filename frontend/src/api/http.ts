import axios, { AxiosError } from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'
import { useAuthStore } from '@/stores/auth'
import type { ApiErrorBody, ApiErrorDetail, ApiValidationIssue } from '@/types'

const CODE_FALLBACK_MESSAGES: Record<string, string> = {
  AUTHENTICATION_REQUIRED: '缺少 API Key',
  INVALID_API_KEY: 'API Key 无效或已失效',
  FORBIDDEN: '无权访问该任务或执行此操作',
  TASK_NOT_FOUND: '任务不存在',
  TEMPLATE_NOT_FOUND: '授权模板不存在',
  TASK_NOT_ACTIVE: '任务当前状态不可签发令牌',
  VALIDATION_ERROR: '请求参数校验失败',
}

const STATUS_FALLBACK_MESSAGES: Record<number, string> = {
  400: '请求参数有误',
  401: '身份认证失败',
  403: '没有权限执行此操作',
  404: '请求的资源不存在',
  405: '请求方法不被允许',
  409: '当前状态不允许执行此操作',
  422: '请求参数校验失败',
  429: '请求过于频繁，请稍后重试',
  500: '服务器内部错误',
  502: '网关错误',
  503: '后端服务暂时不可用',
  504: '网关超时',
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly serverMessage: string | null

  constructor(status: number, code: string, message: string, serverMessage: string | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.serverMessage = serverMessage
  }
}

function statusFallbackMessage(status: number): string {
  return STATUS_FALLBACK_MESSAGES[status] ?? (status >= 500 ? '服务器处理请求失败' : '请求失败')
}

function formatValidationIssues(detail: unknown[]): string {
  const issues = detail.filter(
    (item): item is ApiValidationIssue => Boolean(item) && typeof item === 'object',
  )
  if (!issues.length) return '请求参数校验失败'

  return issues
    .map((issue) => {
      const location = Array.isArray(issue.loc)
        ? issue.loc.filter((part) => part !== 'body').join('.')
        : ''
      const text = typeof issue.msg === 'string' && issue.msg.trim() ? issue.msg.trim() : '参数不合法'
      return location ? `${location}: ${text}` : text
    })
    .join('；')
}

function isApiErrorDetail(detail: unknown): detail is ApiErrorDetail {
  return Boolean(detail) && typeof detail === 'object' && !Array.isArray(detail)
}

function normalizeAxiosError(error: AxiosError): ApiError {
  const response = error.response
  if (!response) {
    const timedOut = error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT'
    const code = timedOut ? 'TIMEOUT' : 'NETWORK_ERROR'
    const message = timedOut
      ? '请求超时，请稍后重试'
      : '无法连接后端服务，请确认后端已启动'
    return new ApiError(0, code, `${message} [${code}]`)
  }

  const status = response.status
  const body = response.data as ApiErrorBody | null | undefined
  const detail = body?.detail

  if (isApiErrorDetail(detail)) {
    const code =
      typeof detail.code === 'string' && detail.code.trim() ? detail.code.trim() : `HTTP_${status}`
    const serverMessage =
      typeof detail.message === 'string' && detail.message.trim() ? detail.message.trim() : null
    const fallback = CODE_FALLBACK_MESSAGES[code] ?? statusFallbackMessage(status)
    return new ApiError(status, code, `${serverMessage ?? fallback} [${code}]`, serverMessage)
  }

  if (Array.isArray(detail)) {
    const message = formatValidationIssues(detail)
    return new ApiError(status, 'VALIDATION_ERROR', `${message} [VALIDATION_ERROR]`)
  }

  if (typeof detail === 'string' && detail.trim()) {
    const code = `HTTP_${status}`
    return new ApiError(status, code, `${detail.trim()} [${code}]`)
  }

  const code = `HTTP_${status}`
  return new ApiError(status, code, `${statusFallbackMessage(status)} [${code}]`)
}

function normalizeError(error: unknown): ApiError {
  if (error instanceof ApiError) return error
  if (axios.isAxiosError(error)) return normalizeAxiosError(error)
  if (error instanceof Error && error.message.trim()) {
    return new ApiError(0, 'CLIENT_ERROR', `${error.message} [CLIENT_ERROR]`)
  }
  return new ApiError(0, 'CLIENT_ERROR', '发生未知错误，请稍后重试 [CLIENT_ERROR]')
}

function handleUnauthorized(apiError: ApiError): void {
  const authStore = useAuthStore()
  const hadKey = Boolean(authStore.apiKey)
  authStore.clearApiKey()

  if (router.currentRoute.value.path !== '/login') {
    if (hadKey) {
      ElMessage.error({
        message: `${apiError.message}，请重新输入 API Key`,
        grouping: true,
        duration: 5500,
        showClose: true,
      })
    }
    void router.replace('/login').catch(() => undefined)
  }
}

const http = axios.create({
  baseURL: '/',
  timeout: 15000,
  headers: {
    Accept: 'application/json',
  },
})

http.interceptors.request.use((config) => {
  const authStore = useAuthStore()
  if (authStore.apiKey) {
    config.headers.set('X-API-Key', authStore.apiKey)
  }
  return config
})

http.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    const apiError = normalizeError(error)
    const skipToast = axios.isAxiosError(error) && Boolean(error.config?.skipErrorToast)

    if (apiError.status === 401) {
      handleUnauthorized(apiError)
    } else if (!skipToast) {
      ElMessage.error({
        message: apiError.message,
        grouping: true,
        duration: 4500,
        showClose: true,
      })
    }

    return Promise.reject(apiError)
  },
)

export default http
