import { arc, pie, type PieArcDatum } from 'd3-shape'
import { ArrowRight, Mail, Timer, TriangleAlert } from 'lucide-react'
import { api, risks, type Risk, type Stats, type Report } from './api'
import { useLoad } from './shared'
import { ScanTable } from './History'
import { Scanner } from './Scanner'

function Distribution({ stats }: { stats: Stats }) {
  const slices = pie<Risk>()
    .sort(null)
    .value((risk) => stats.counts[risk])([...risks])
  const shape = arc<PieArcDatum<Risk>>().innerRadius(76).outerRadius(127)
  return (
    <div className="distribution">
      <svg
        viewBox="-128 -128 256 256"
        role="img"
        aria-label={'Risk distribution for ' + stats.total + ' scans'}
      >
        {!stats.total && <circle r="101" stroke="var(--track)" strokeWidth="51" fill="none" />}
        {slices.map((slice) => {
          const [x, y] = shape.centroid(slice)
          const percent = stats.total ? (100 * slice.value) / stats.total : 0
          return (
            <g key={slice.data} className={slice.data}>
              {slice.value > 0 && (
                <path d={shape(slice) ?? ''} fill="var(--risk)">
                  <title>
                    {slice.data}: {slice.value} scans
                  </title>
                </path>
              )}
              {percent >= 9 && (
                <text x={x} y={y} className="percent">
                  {Math.round(percent)}%
                </text>
              )}
            </g>
          )
        })}
        <text y="-10" fontSize={stats.total > 9999 ? 22 : 41} fontWeight="750">
          {stats.total.toLocaleString()}
        </text>
        <text y="23" fill="var(--muted)" fontSize="19">
          {stats.total === 1 ? 'scan' : 'scans'}
        </text>
      </svg>
      <ul>
        {risks.map((risk) => (
          <li key={risk} className={risk}>
            <i />
            {risk}
            <strong>{stats.counts[risk].toLocaleString()}</strong>
          </li>
        ))}
      </ul>
    </div>
  )
}
const recent = () => api.scans(1, 5, '')
export function Overview({ onReport }: { onReport: (report: Report) => void }) {
  const stats = useLoad(api.stats)
  const scans = useLoad(recent)
  const data = stats.data
  return (
    <div className="overview grid">
      {data ? (
        <div className="metrics grid grid-cols-3">
          <div className="panel">
            <Mail />
            <div>
              Total scans<strong>{data.total.toLocaleString()}</strong>
            </div>
          </div>
          <div className="panel Critical">
            <TriangleAlert />
            <div>
              Critical scans<strong>{data.counts.Critical.toLocaleString()}</strong>
            </div>
          </div>
          <div className="panel">
            <Timer />
            <div>
              Avg. scan time
              <strong>
                {data.average_duration_ms === null
                  ? '—'
                  : data.average_duration_ms.toFixed(1) + ' ms'}
              </strong>
            </div>
          </div>
        </div>
      ) : (
        <section className="panel">{stats.state}</section>
      )}
      <div className="middle grid">
        <section className="panel risk-panel">
          <h2>Risk distribution</h2>
          {data ? <Distribution stats={data} /> : <p className="message">Waiting for statistics</p>}
        </section>
        <Scanner compact onReport={onReport} />
      </div>
      <section className="panel recent">
        <div className="flex items-center justify-between">
          <h2>Recent scans</h2>
          <a className="link flex items-center gap-2" href="#history">
            View all <ArrowRight />
          </a>
        </div>
        {scans.data ? <ScanTable compact items={scans.data.items} /> : scans.state}
      </section>
    </div>
  )
}
