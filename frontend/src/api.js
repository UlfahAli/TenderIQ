const origin = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')

async function request(path, { token, method = 'GET', body, download = false } = {}) {
  const headers = new Headers()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (body && !(body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(body)
  }
  const response = await fetch(origin + path, { method, headers, body })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}))
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map(item => `${item.loc.slice(1).join(' · ')}: ${item.msg}`).join('. ')
      : payload.detail
    throw Object.assign(new Error(detail || `Request failed (${response.status})`), { status: response.status })
  }
  return download ? response.blob() : response.json()
}

export const api = (path, options) => request('/api/v1' + path, options)
export const getDemoConfig = () => request('/demo-config')
export const getDemoSession = role => request('/demo-session/' + role, { method: 'POST' })

export const roles = {
  customer: 'Customer',
  relationship_manager: 'Relationship manager',
  analyst: 'Analyst',
  approver: 'Approver',
  administrator: 'Administrator',
}

export const titleCase = value => value
  ?.replaceAll('_', ' ')
  .replace(/^./, char => char.toUpperCase())

export const readableState = state => ({
  analysing: 'In analysis', analysis_failed: 'Analysis failed', released: 'Report ready',
  in_progress: 'In progress', first_review: 'First review', second_review: 'Second review',
  returned_for_correction: 'Needs correction',
}[state] || titleCase(state))

export const formatDate = value => value
  ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
    .format(new Date(value.length === 10 ? value + 'T12:00:00' : value))
  : 'Not scheduled'

export function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
