export const risks = ['Critical', 'High', 'Medium', 'Low'] as const
export type Risk = (typeof risks)[number]
export interface Stats {
  total: number
  counts: Record<Risk, number>
  average_duration_ms: number | null
  engine_version: string
}
export interface Scan {
  id: string
  created_at: string
  score: number
  classification: Risk
  engine_version: string
  duration_ms: number
}
export interface Finding {
  rule_id: string
  title: string
  category: string
  points: number
  explanation: string
  evidence: string | null
  scoring_note?: string | null
}
export interface Report extends Scan {
  summary: string
  findings: Finding[]
  limitations: string[]
}
export interface Action {
  id: string
  event: 'scan_created' | 'report_viewed'
  created_at: string
  request_id: string
  scan_id: string
}
export interface Page<T> {
  total: number
  page: number
  page_size: number
  items: T[]
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...options,
    signal: options.signal ?? AbortSignal.timeout(30000),
  }).catch(() => {
    throw new Error('Could not reach the API. Check your connection and try again.')
  })
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const id = response.headers.get('X-Request-ID')
    const message =
      typeof data?.message === 'string'
        ? data.message
        : 'The service is unavailable. Please try again.'
    throw new Error(id ? message + ' Request ID: ' + id : message)
  }
  return data
}

// Navigation can remount the scanner while an earlier upload is still pending.
let uploading = false

export const api = {
  ready: () =>
    request<{ status: string; engine_version: string }>('/health/ready', {
      signal: AbortSignal.timeout(5500),
    }),
  stats: () => request<Stats>('/api/v1/stats'),
  scans: (page: number, limit: number, filter: Risk | '', prefix = '') => {
    const params = new URLSearchParams({ page: String(page), page_size: String(limit) })
    if (filter) params.set('classification', filter)
    if (prefix) params.set('scan_id', prefix)
    return request<Page<Scan>>('/api/v1/scans?' + params)
  },
  actions: (page: number) =>
    request<Page<Action>>('/api/v1/actions?page=' + page + '&page_size=10'),
  report: (id: string) => request<Report>('/api/v1/scans/' + encodeURIComponent(id)),
  upload: async (file: File) => {
    if (uploading) throw new Error('A scan is already in progress.')
    // Let fetch set the multipart boundary. A failed response may follow a
    // committed scan, so retrying automatically could create a duplicate.
    const body = new FormData()
    body.append('file', file)
    uploading = true
    try {
      return await request<Report>('/api/v1/scans', { method: 'POST', body })
    } finally {
      uploading = false
    }
  },
}
