let csrf = ''
let onUnauthorized = () => {}

export class ApiError extends Error {
  constructor(message, status, kind = '') {
    super(message)
    this.status = status
    this.kind = kind
  }
}

export const setCsrf = (value) => (csrf = value)
export const whenUnauthorized = (fn) => (onUnauthorized = fn)

export async function api(path, { method = 'GET', body } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') headers['X-CSRF-Token'] = csrf
  let response
  try {
    response = await fetch('/api' + path, {
      method,
      headers,
      credentials: 'same-origin',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError('连不上服务器，请检查网络', 0)
  }
  const data = await response.json().catch(() => ({}))
  if (response.status === 401 && path !== '/login') onUnauthorized()
  if (!response.ok) throw new ApiError(data.error || `请求失败（HTTP ${response.status}）`, response.status, data.kind)
  return data
}

/** Live updates. EventSource reconnects by itself; onState reports whether it is connected. */
export function openStream(onMessage, onState) {
  const source = new EventSource('/api/stream')
  source.onopen = () => onState(true)
  source.onerror = () => onState(false)
  source.onmessage = (e) => {
    try {
      onMessage(JSON.parse(e.data))
    } catch {
      /* ignore malformed frames */
    }
  }
  return () => source.close()
}
