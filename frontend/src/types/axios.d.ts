export {}

import 'axios'

declare module 'axios' {
  export interface AxiosRequestConfig {
    skipErrorToast?: boolean
  }

  export interface InternalAxiosRequestConfig {
    skipErrorToast?: boolean
  }
}
