import { useCallback } from 'react'
import {
  ArrowLeft,
  CircleCheck,
  Info,
  ShieldCheck,
  UserRoundCheck,
  Link2,
  MessagesSquare,
  Paperclip,
  Network,
  ShieldAlert,
  type LucideIcon,
} from 'lucide-react'
import { api, type Report, type Finding } from './api'
import { Badge, Identifier, time, useLoad } from './shared'

const icons = new Map<string, LucideIcon>([
  ['Sender', UserRoundCheck],
  ['Links', Link2],
  ['Attachments', Paperclip],
  ['Wording', MessagesSquare],
  ['Context', Network],
])

function FindingGroup({
  category,
  items,
  historical,
}: {
  category: string
  items: Finding[]
  historical: boolean
}) {
  const Icon = icons.get(category) ?? ShieldAlert
  return (
    <section className="finding-group">
      <h3>
        <Icon />
        {category}
      </h3>
      {items.map((item) => (
        <article key={item.rule_id}>
          <div className="flex items-start justify-between gap-3">
            <h4>{item.title}</h4>
            <strong className={'points ' + (item.points ? 'awarded' : '')}>
              {item.points ? '+' + item.points + ' pts' : '0 pts'}
            </strong>
          </div>
          <p>{item.explanation}</p>
          {!item.points && (
            <p className="limit">
              <Info />
              {item.scoring_note ?? 'This finding added no points.'}
            </p>
          )}
          {!historical && item.evidence && (
            <div className="evidence">
              Evidence <code>{item.evidence}</code>
            </div>
          )}
        </article>
      ))}
    </section>
  )
}

export function HistoricalReport({ id }: { id: string }) {
  // Only the original upload can show evidence. A saved URL loads the reduced report.
  const { data, state } = useLoad(useCallback(() => api.report(id), [id]))
  return data ? (
    <Investigation report={data} historical />
  ) : (
    <section className="panel">{state}</section>
  )
}

export function Investigation({
  report,
  historical = false,
}: {
  report: Report
  historical?: boolean
}) {
  const groups = new Map<string, Finding[]>()
  for (const finding of report.findings) {
    groups.set(finding.category, [...(groups.get(finding.category) ?? []), finding])
  }
  return (
    <div className="investigation grid gap-5">
      <a href="#history" className="link back flex items-center gap-2">
        <ArrowLeft />
        Back to History
      </a>
      <section className="panel assessment">
        <div className={'meter ' + report.classification}>
          <svg viewBox="0 0 120 120" aria-hidden="true">
            <circle cx="60" cy="60" r="53" fill="none" stroke="var(--track)" strokeWidth="10" />
            <circle
              cx="60"
              cy="60"
              r="53"
              fill="none"
              stroke="var(--risk)"
              strokeWidth="10"
              pathLength="100"
              strokeDasharray={report.score + ' 100'}
              transform="rotate(-90 60 60)"
            />
          </svg>
          <div>
            <strong>{report.score}</strong> / 100
          </div>
        </div>
        <div>
          <div className="flex gap-3 items-center flex-wrap">
            <h2>Risk assessment</h2>
            <Badge risk={report.classification} />
          </div>
          <div className="recommendation">
            <strong>Recommended action</strong>
            <p>{report.summary}</p>
            {report.classification === 'Low' && (
              <p>Verify unexpected requests before responding.</p>
            )}
          </div>
          <p className="note">The score is heuristic. It does not represent a probability.</p>
        </div>
        <dl>
          <div>
            <dt>Scan ID</dt>
            <dd>
              <Identifier id={report.id} />
            </dd>
          </div>
          <div>
            <dt>Created (UTC)</dt>
            <dd>{time(report.created_at)}</dd>
          </div>
          <div>
            <dt>Duration</dt>
            <dd>{report.duration_ms} ms</dd>
          </div>
          <div>
            <dt>Engine</dt>
            <dd>v{report.engine_version}</dd>
          </div>
        </dl>
      </section>
      <section className="panel findings">
        <h2>Findings ({report.findings.length})</h2>
        <p className="note flex items-center gap-2">
          {historical ? (
            <>
              <Info />
              Historical report · Evidence was not retained.
            </>
          ) : (
            <>
              <CircleCheck />
              Scan complete · Available evidence is shown only in this response.
            </>
          )}
        </p>
        {!groups.size && (
          <p className="message">
            <ShieldCheck />
            No rules matched this email.
          </p>
        )}
        {Array.from(groups, ([category, items]) => (
          <FindingGroup key={category} category={category} items={items} historical={historical} />
        ))}
      </section>
      <section className="panel limitations">
        <h2>Analysis limitations</h2>
        {report.limitations.length ? (
          <ul>
            {report.limitations.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ) : (
          <p>No additional limitations reported by the engine.</p>
        )}
      </section>
    </div>
  )
}
