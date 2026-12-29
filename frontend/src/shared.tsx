import { useCallback, useEffect, useState } from 'react'
import { Check, ChevronLeft, ChevronRight, Copy, LoaderCircle, TriangleAlert } from 'lucide-react'
import type { Risk } from './api'

export function useLoad<T>(load: () => Promise<T>) {
  const [attempt, retry] = useState(0)
  const [result, setResult] = useState<{
    load: typeof load
    attempt: number
    value?: T
    error?: string
  }>()
  useEffect(() => {
    let active = true
    load()
      .then((value) => {
        if (active) setResult({ load, attempt, value })
      })
      .catch((error) => {
        if (active) setResult({ load, attempt, error: error.message })
      })
    return () => {
      active = false
    }
  }, [load, attempt])
  const current = result?.load === load && result.attempt === attempt ? result : undefined
  const reload = useCallback(() => retry((n) => n + 1), [])
  return {
    reload,
    data: current?.value,
    state: current?.error ? (
      <div className="message" role="alert">
        <TriangleAlert />
        {current.error}
        <button className="link" onClick={reload}>
          Retry
        </button>
      </div>
    ) : (
      <div className="message" role="status">
        <LoaderCircle className="animate-spin" />
        Loading…
      </div>
    ),
  }
}

export function Badge({ risk }: { risk: Risk }) {
  return <span className={'badge ' + risk}>{risk}</span>
}
export function time(iso: string, short = false) {
  const utc = new Date(iso).toISOString()
  return short ? utc.slice(11, 19) : utc.slice(0, 19).replace('T', ' ')
}

export function Identifier({ id, short = false }: { id: string; short?: boolean }) {
  const [status, setStatus] = useState('')
  useEffect(() => {
    if (!status) return
    const timer = setTimeout(() => setStatus(''), 2500)
    return () => clearTimeout(timer)
  }, [status])
  async function copy() {
    try {
      await navigator.clipboard.writeText(id)
      setStatus('Copied full ID')
    } catch {
      setStatus('Select the ID to copy')
    }
  }
  return (
    <span className="identifier">
      <code title={id}>{short && !status.startsWith('Select') ? id.slice(0, 8) : id}</code>
      <button type="button" title={id} aria-label={'Copy ' + id} onClick={copy}>
        {status === 'Copied full ID' ? <Check /> : <Copy />}
      </button>
      <span role="status" className="copy-feedback">
        {status}
      </span>
    </span>
  )
}

export function Pager({
  total,
  page,
  page_size,
  onPage,
}: {
  total: number
  page: number
  page_size: number
  onPage: (page: number) => void
}) {
  const pages = Math.max(1, Math.ceil(total / page_size))
  return (
    <div className="pager flex items-center justify-between">
      <span>
        {total.toLocaleString()} {total === 1 ? 'record' : 'records'}
      </span>
      <div className="flex items-center gap-3">
        <button
          className="secondary"
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft />
        </button>
        Page {page} of {pages}
        <button
          className="secondary"
          aria-label="Next page"
          disabled={page >= pages}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight />
        </button>
      </div>
    </div>
  )
}
