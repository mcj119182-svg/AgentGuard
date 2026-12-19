import http from './http'
import type {
  AuditEvent,
  TaskCreatedResponse,
  TaskCreateRequest,
  TaskDetail,
  TaskTokenResponse,
} from '@/types'

export async function createTask(payload: TaskCreateRequest): Promise<TaskCreatedResponse> {
  const body: TaskCreateRequest = {
    goal: payload.goal,
    template_id: payload.template_id,
  }
  const { data } = await http.post<TaskCreatedResponse>('/api/v1/tasks', body)
  return data
}

export async function getTask(
  taskId: string,
  options?: { silent?: boolean },
): Promise<TaskDetail> {
  const { data } = await http.get<TaskDetail>(`/api/v1/tasks/${encodeURIComponent(taskId)}`, {
    skipErrorToast: options?.silent,
  })
  return data
}

export async function getTaskToken(taskId: string): Promise<TaskTokenResponse> {
  const { data } = await http.get<TaskTokenResponse>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/token`,
  )
  return data
}

export async function getTaskAudit(
  taskId: string,
  options?: { silent?: boolean },
): Promise<AuditEvent[]> {
  const { data } = await http.get<AuditEvent[]>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/audit`,
    { skipErrorToast: options?.silent },
  )
  return data
}
