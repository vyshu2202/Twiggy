const base = (import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')
const tokenKey = 'twiggy.token'

export const session = {
  get: () => sessionStorage.getItem(tokenKey),
  set: token => sessionStorage.setItem(tokenKey, token),
  clear: () => sessionStorage.removeItem(tokenKey),
}

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status }
}

function validationMessage(detail) {
  if (!Array.isArray(detail)) return null
  const messages = detail.slice(0, 3).map(error => {
    const field = (error.loc || []).filter(part => part !== 'body').join('.')
    const message = String(error.msg || 'Invalid value').replace(/^Value error, /, '')
    return field ? `${field}: ${message}` : message
  })
  return messages.length ? messages.join(' · ') : null
}

export async function request(path, { method = 'GET', body, auth = true, signal } = {}) {
  const token = auth ? session.get() : null
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = `Bearer ${token}`
  let response
  try {
    response = await fetch(`${base}${path}`, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'Cannot reach Twiggy. Check your connection and try again.')
  }
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && token) {
      session.clear()
      window.dispatchEvent(new Event('twiggy:unauthorized'))
    }
    const detail = typeof data?.detail === 'string' ? data.detail :
      response.status === 422 ? validationMessage(data?.detail) || 'Please check the information you entered.' : null
    throw new ApiError(response.status, detail || 'Something went wrong. Please try again.')
  }
  if (data === null) throw new ApiError(502, 'Unexpected response from Twiggy.')
  return data
}

export function query(values) {
  const params = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => {
    if (value !== '' && value !== null && value !== undefined) params.set(key, String(value))
  })
  return params.toString()
}

export async function streamRequest(path, body, { onEvent, signal } = {}) {
  const token = session.get()
  const headers = { 'Content-Type': 'application/json', Accept: 'text/event-stream, application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let response
  try {
    response = await fetch(`${base}${path}`, { method: 'POST', headers, body: JSON.stringify(body), signal })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'Cannot reach Twiggy. Check your connection and try again.')
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    if (response.status === 401 && token) {
      session.clear()
      window.dispatchEvent(new Event('twiggy:unauthorized'))
    }
    const detail = typeof data?.detail === 'string' ? data.detail : null
    throw new ApiError(response.status, detail || 'Something went wrong. Please try again.')
  }
  const type = response.headers?.get?.('content-type') || ''
  if (!type.includes('text/event-stream') || !response.body?.getReader) {
    const data = await response.json().catch(() => null)
    if (data === null) throw new ApiError(502, 'Unexpected response from Twiggy.')
    return data
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let donePayload = null
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''
    for (const part of parts) {
      const line = part.split('\n').find(l => l.startsWith('data: '))
      if (!line) continue
      const event = JSON.parse(line.slice(6))
      if (event.type === 'error') throw new ApiError(event.status || 500, event.detail || 'Something went wrong.')
      if (event.type === 'done') donePayload = event
      onEvent?.(event)
    }
  }
  if (!donePayload) throw new ApiError(502, 'Stream ended unexpectedly.')
  return donePayload
}

export const money = value => value == null ? '—' : new Intl.NumberFormat('en-IN', {
  style: 'currency', currency: 'INR', maximumFractionDigits: 2, minimumFractionDigits: 0,
}).format(Number(value))
