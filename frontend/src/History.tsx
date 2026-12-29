import { useCallback, useState } from 'react'
import { ChevronRight, Eye, ScanLine, Search, X } from 'lucide-react'
import { api, risks, type Risk, type Scan } from './api'
import { Badge, Identifier, Pager, time, useLoad } from './shared'

export function ScanTable({ items, compact = false }: { items: Scan[]; compact?: boolean }) {
  if (!items.length) return <p className="message">No matching scans yet.</p>
  return (
    <div className="table-wrap">
      <table className="scans">
        <thead>
          <tr>
            <th>Scan ID</th>
            <th>{compact ? 'Time' : 'Date and time'} (UTC)</th>
            <th>Risk score</th>
            <th>Severity</th>
            <th>Duration</th>
            <th aria-label="Report" />
          </tr>
        </thead>
        <tbody>
          {items.map((scan) => (
            <tr key={scan.id}>
              <td>
                <a className="row-link" title={scan.id} href={'#report/' + scan.id}>
                  <code>{scan.id.slice(0, 8)}</code>
                </a>
              </td>
              <td>
                <time dateTime={scan.created_at} title={time(scan.created_at) + ' UTC'}>
                  {time(scan.created_at, compact)}
                </time>
              </td>
              <td>
                <div className={'score ' + scan.classification}>
                  <code>{scan.score}</code>
                  <div>
                    <i style={{ width: scan.score + '%' }} />
                  </div>
                </div>
              </td>
              <td>
                <Badge risk={scan.classification} />
              </td>
              <td>{scan.duration_ms} ms</td>
              <td>
                <ChevronRight />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export interface HistoryQuery {
  filter: Risk | ''
  page: number
  prefix: string
}

export function History({
  query,
  onChange,
}: {
  query: HistoryQuery
  onChange: (query: HistoryQuery) => void
}) {
  const { filter, page, prefix } = query
  const [input, setInput] = useState(prefix)
  const [invalid, setInvalid] = useState(false)
  const { data, state } = useLoad(
    useCallback(() => api.scans(page, 10, filter, prefix), [page, filter, prefix]),
  )
  function search(value: string) {
    const term = value.trim().toLowerCase()
    const digits = term.replaceAll('-', '')
    const canonical = digits
      .padEnd(32, '0')
      .replace(/^(.{8})(.{4})(.{4})(.{4})(.*)$/, '$1-$2-$3-$4-$5')
    if (
      term &&
      (!/^[a-f0-9]{1,32}$/.test(digits) || (term.includes('-') && !canonical.startsWith(term)))
    ) {
      setInvalid(true)
      return
    }
    setInvalid(false)
    setInput(term)
    onChange({ filter, page: 1, prefix: term })
  }
  return (
    <section className="panel listing">
      <div className="toolbar flex items-center justify-between gap-3 flex-wrap">
        <h2>All scans</h2>
        <form
          className="search-form"
          role="search"
          onSubmit={(event) => {
            event.preventDefault()
            search(input)
          }}
        >
          <input
            type="text"
            aria-label="Scan ID"
            placeholder="Scan ID or prefix"
            autoComplete="off"
            spellCheck={false}
            value={input}
            aria-invalid={invalid}
            aria-describedby={invalid ? 'search-error' : undefined}
            onChange={(event) => {
              setInput(event.target.value)
              setInvalid(false)
              if (!event.target.value && prefix) search('')
            }}
          />
          {(input || prefix) && (
            <button type="button" aria-label="Clear search" onClick={() => search('')}>
              <X />
            </button>
          )}
          <button type="submit" aria-label="Search scans">
            <Search />
          </button>
        </form>
        <label>
          Severity{' '}
          <select
            value={filter}
            onChange={(event) => {
              onChange({ ...query, filter: event.target.value as Risk | '', page: 1 })
            }}
          >
            <option value="">All severities</option>
            {risks.map((risk) => (
              <option key={risk}>{risk}</option>
            ))}
          </select>
        </label>
      </div>
      {invalid && (
        <p id="search-error" className="error" role="alert">
          Enter a hexadecimal ID or prefix with optional UUID separators.
        </p>
      )}
      {prefix && (
        <p className="note search-summary">
          Showing results for <code>{prefix}</code>
        </p>
      )}
      {data ? (
        <>
          {!data.items.length && prefix ? (
            <p role="status" className="message">
              No scans match this ID and severity.
            </p>
          ) : (
            <ScanTable items={data.items} />
          )}
          <Pager {...data} onPage={(page) => onChange({ ...query, page })} />
        </>
      ) : (
        state
      )}
    </section>
  )
}

export function Activity() {
  const [page, setPage] = useState(1)
  const { data, state } = useLoad(useCallback(() => api.actions(page), [page]))
  return (
    <section className="panel listing">
      <h2>Recent activity</h2>
      {!data ? (
        state
      ) : !data.items.length ? (
        <p className="message">No recorded activity yet.</p>
      ) : (
        <>
          <div className="table-wrap">
            <table className="events">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Date and time (UTC)</th>
                  <th>Scan ID</th>
                  <th>Request ID</th>
                  <th aria-label="Report" />
                </tr>
              </thead>
              <tbody>
                {data.items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <a
                        className={'link flex items-center gap-2 ' + item.event}
                        href={'#report/' + item.scan_id}
                      >
                        {item.event === 'scan_created' ? (
                          <>
                            <ScanLine />
                            Scan created
                          </>
                        ) : (
                          <>
                            <Eye />
                            Report viewed
                          </>
                        )}
                      </a>
                    </td>
                    <td>{time(item.created_at)}</td>
                    <td>
                      <Identifier id={item.scan_id} short />
                    </td>
                    <td>
                      <Identifier id={item.request_id} short />
                    </td>
                    <td>
                      <a
                        href={'#report/' + item.scan_id}
                        aria-label={'View report ' + item.scan_id}
                      >
                        <ChevronRight />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager {...data} onPage={setPage} />
        </>
      )}
    </section>
  )
}
