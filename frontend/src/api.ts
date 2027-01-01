// Central API client. All state-changing requests include the CSRF token from the session.
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) || ''

let csrfToken: string | null = null

export function setCsrfToken(token: string | null) {
  csrfToken = token
}

export function getCsrfToken() {
  return csrfToken
}

export class ApiError extends Error {
  status: number
  code: string
  detail: unknown
  constructor(message: string, status: number, code = 'error', detail: unknown = null) {
    super(message)
    this.status = status
    this.code = code
    this.detail = detail
  }
}

type ApiOptions = Omit<RequestInit, 'body'> & { body?: unknown; rawBody?: BodyInit }

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const method = (options.method || 'GET').toUpperCase()
  const headers = new Headers(options.headers || {})
  let body = options.rawBody
  if (options.body !== undefined) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(options.body)
  }
  if (method !== 'GET' && method !== 'HEAD' && csrfToken) {
    headers.set('X-CSRF-Token', csrfToken)
  }
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { ...options, method, headers, body, credentials: 'include' })
  } catch {
    throw new ApiError('Cannot reach the backend. Check that the API server is running.', 0, 'network_error')
  }
  const text = await response.text()
  let data: any = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }
  if (!response.ok) {
    const detail = data?.detail
    let message = `Request failed (${response.status})`
    let code = 'http_error'
    if (typeof detail === 'string') message = detail
    else if (Array.isArray(detail)) message = detail.map((d: any) => d.msg || JSON.stringify(d)).join('; ')
    else if (detail && typeof detail === 'object') {
      message = detail.message || message
      code = detail.code || code
    }
    throw new ApiError(message, response.status, code, detail)
  }
  return data as T
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const response = await fetch(`${API_BASE}${path}`, { credentials: 'include' })
  if (!response.ok) {
    let message = `Download failed (${response.status})`
    try {
      const data = await response.json()
      message = data?.detail?.message || message
    } catch { /* ignore */ }
    throw new ApiError(message, response.status)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return 'Something went wrong.'
}

export function fmtDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { year: 'numeric', month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export function fmtRelative(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  const diff = Date.now() - date.getTime()
  if (Number.isNaN(diff)) return value
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins}m ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  if (days < 30) return `${days}d ago`
  return date.toLocaleDateString()
}

export function fmtNumber(value: unknown): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—'
  return value.toLocaleString(undefined, { maximumFractionDigits: 4 })
}

export function pct(value: unknown): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—'
  return `${(value * 100).toFixed(1)}%`
}
