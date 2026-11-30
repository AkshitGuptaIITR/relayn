import type { ApiErrorPayload, ValidationErrorItem } from '../types/auth'

let csrfToken: string | null = null
let unauthorizedHandler: (() => void) | null = null

export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

export function getCsrfToken(): string | null {
  return csrfToken
}

/** Register a global callback invoked when non-auth endpoints return HTTP 401. */
export function registerUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export class ApiRequestError extends Error {
  readonly status: number
  readonly retryAfterSeconds?: number
  readonly rawDetail?: unknown

  constructor(
    message: string,
    status: number,
    options?: { retryAfterSeconds?: number; rawDetail?: unknown }
  ) {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
    this.retryAfterSeconds = options?.retryAfterSeconds
    this.rawDetail = options?.rawDetail
  }
}

function formatValidationItems(items: ValidationErrorItem[]): string {
  return items
    .map((item) => {
      const path = item.loc?.filter((part) => part !== 'body').join('.')
      return path ? `${path}: ${item.msg}` : item.msg
    })
    .join('; ')
}

function extractErrorMessage(payload: ApiErrorPayload, fallback: string): string {
  if (typeof payload.detail === 'string' && payload.detail.trim()) {
    return payload.detail
  }
  if (Array.isArray(payload.detail) && payload.detail.length > 0) {
    return formatValidationItems(payload.detail)
  }
  if (typeof payload.message === 'string' && payload.message.trim()) {
    return payload.message
  }
  if (typeof payload.error === 'string' && payload.error.trim()) {
    return payload.error
  }
  return fallback
}

function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue) return undefined
  const numeric = Number(headerValue)
  if (!Number.isNaN(numeric) && numeric >= 0) {
    return numeric
  }
  const dateMs = Date.parse(headerValue)
  if (!Number.isNaN(dateMs)) {
    return Math.max(0, Math.ceil((dateMs - Date.now()) / 1000))
  }
  return undefined
}

const AUTH_EXEMPT_PREFIXES = ['/api/auth/login', '/api/auth/me']

export async function apiClient<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers || {})

  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }

  const method = (options.method || 'GET').toUpperCase()
  if (['POST', 'PUT', 'DELETE', 'PATCH'].includes(method) && csrfToken) {
    headers.set('x-csrf-token', csrfToken)
  }

  const response = await fetch(endpoint, {
    ...options,
    headers,
    credentials: 'include',
  })

  if (!response.ok) {
    const retryAfterSeconds = parseRetryAfter(response.headers.get('Retry-After'))
    let message = `Request failed (HTTP ${response.status})`
    let rawDetail: unknown

    try {
      const errorJson = (await response.json()) as ApiErrorPayload
      rawDetail = errorJson.detail ?? errorJson
      message = extractErrorMessage(errorJson, message)
    } catch {
      try {
        const text = await response.text()
        if (text.trim()) {
          message = text
          rawDetail = text
        }
      } catch {
        // Keep HTTP status fallback
      }
    }

    if (
      response.status === 401 &&
      unauthorizedHandler &&
      !AUTH_EXEMPT_PREFIXES.some((prefix) => endpoint.startsWith(prefix))
    ) {
      unauthorizedHandler()
    }

    throw new ApiRequestError(message, response.status, {
      retryAfterSeconds,
      rawDetail,
    })
  }

  if (response.status === 204) {
    return {} as T
  }

  return response.json() as Promise<T>
}
