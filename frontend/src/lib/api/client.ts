import createClient from 'openapi-fetch'
import type { components, paths } from './schema'

export type S = components['schemas']

/** Lỗi API theo docs/07: {error:{code,message,details}}. */
export class ApiError extends Error {
  status: number
  code: string
  details: Record<string, unknown> | null
  constructor(status: number, code: string, message: string, details: Record<string, unknown> | null = null) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

let refreshing: Promise<boolean> | null = null

/** Access token hết hạn → gọi /auth/refresh đúng một lần (gộp các request song song) rồi thử lại. */
async function refreshOnce(): Promise<boolean> {
  refreshing ??= fetch('/api/v1/auth/refresh', { method: 'POST', credentials: 'same-origin' })
    .then((r) => r.ok)
    .finally(() => setTimeout(() => (refreshing = null), 0))
  return refreshing
}

const SKIP_REFRESH = ['/api/v1/auth/login', '/api/v1/auth/refresh', '/api/v1/auth/logout']

export async function authFetch(input: Request): Promise<Response> {
  const retry = input.clone()
  const res = await fetch(input)
  if (res.status !== 401 || SKIP_REFRESH.some((p) => new URL(input.url).pathname === p)) return res
  if (!(await refreshOnce())) {
    onUnauthenticated()
    return res
  }
  return fetch(retry)
}

let onUnauthenticated = () => {}
export function setUnauthenticatedHandler(fn: () => void) {
  onUnauthenticated = fn
}

export const api = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: 'same-origin',
  fetch: authFetch,
})

async function toApiError(res: Response, body: unknown): Promise<ApiError> {
  const e = (body as { error?: { code?: string; message?: string; details?: Record<string, unknown> } } | undefined)?.error
  return new ApiError(res.status, e?.code ?? 'INTERNAL_ERROR', e?.message ?? 'Lỗi hệ thống, vui lòng thử lại sau', e?.details ?? null)
}

/** Lấy data hoặc ném ApiError — dùng trong queryFn/mutationFn. */
export async function unwrap<T>(p: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await p
  if (!response.ok) throw await toApiError(response, error)
  return data as T
}

/** Upload multipart (openapi-fetch không tự dựng FormData). */
export async function upload<T>(url: string, form: FormData): Promise<T> {
  const res = await authFetch(new Request(new URL(url, window.location.origin), { method: 'POST', body: form, credentials: 'same-origin' }))
  const body = await res.json().catch(() => undefined)
  if (!res.ok) throw await toApiError(res, body)
  return body as T
}
