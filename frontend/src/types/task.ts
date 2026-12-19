export type TaskStatus = 'queued' | 'running' | 'completed' | 'failed'
export type SupportedToolName = 'call_echo' | 'read_file'

export interface TaskCreateRequest {
  goal: string
  template_id: string
}

export interface TaskExecutionConfig {
  tool_name: SupportedToolName
  arguments: Record<string, unknown>
}

export interface TaskCreatedResponse {
  id: string
  status: TaskStatus
  template_id: string
  max_tool_calls: number
  created_at: string
}

export interface AuthorizationSnapshot {
  task_id: string
  user_id: number
  template_id: string
  template_version: string
  allowed_tools: string[]
  allowed_paths: string[]
  allowed_actions: string[]
  allowed_recipients: string[]
  data_scope: Record<string, unknown>
  max_tool_calls: number
}

export interface TaskDetail {
  id: string
  user_id: number
  goal: string
  status: TaskStatus
  template_id: string
  max_tool_calls: number
  tool_call_count: number
  attempt_count: number
  execution_config: TaskExecutionConfig | null
  result_summary: string | null
  result_payload: Record<string, unknown> | null
  error_code: string | null
  error_message: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  authorization: AuthorizationSnapshot
}

export interface TaskTokenResponse {
  access_token: string
  token_type: string
  expires_in: number
}

export interface AuditPayload {
  decision?: string
  reason_code?: string
  tool?: string
  path?: string
  action?: string
  [key: string]: unknown
}

export interface AuditEvent {
  id: number
  event_id: string
  task_id: string
  event_type: string
  actor_type: string
  actor_id: string | null
  tool_call_id: string | null
  client_call_id: string | null
  payload: AuditPayload
  created_at: string
}

export interface LocalTaskRecord {
  id: string
  template_id: string
  goal: string
  created_at: string
}
