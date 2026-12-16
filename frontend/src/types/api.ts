export interface ApiErrorDetail {
  code: string
  message?: string
}

export interface ApiValidationIssue {
  loc?: Array<string | number>
  msg?: string
  type?: string
}

export interface ApiErrorBody {
  detail?: ApiErrorDetail | ApiValidationIssue[] | string | null
}
