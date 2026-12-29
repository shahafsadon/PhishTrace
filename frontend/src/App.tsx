import { useEffect, useState } from 'react'
import { ClipboardList, Clock3, House, Moon, Plus, Search, Sun } from 'lucide-react'
import { api, type Report } from './api'
import { Overview } from './Overview'
import { History, Activity, type HistoryQuery } from './History'
import { Scanner } from './Scanner'
import { HistoricalReport, Investigation } from './Report'

const pages = [
  { key: 'overview', title: 'Overview', description: 'Email risk and scan activity', icon: House },
  {
    key: 'scanner',
    title: 'Email Scanner',
    description: 'Analyze an email for phishing signals',
    icon: Search,
  },
  {
    key: 'history',
    title: 'Scan History',
    description: 'Review previous assessments',
    icon: Clock3,
  },
  {
    key: 'activity',
    title: 'Activity Log',
    description: 'Scan and report events',
    icon: ClipboardList,
  },
]
function Status() {
  const [ready, setReady] = useState<boolean>()
  const [version, setVersion] = useState<string>()
  useEffect(() => {
    let active = true
    let pending = false
    let lastCheck = 0
    async function check() {
      if (document.hidden || pending || Date.now() - lastCheck < 5000) return
      lastCheck = Date.now()
      pending = true
      try {
        const status = await api.ready()
        if (active) {
          setReady(status.status === 'ready')
          setVersion(status.engine_version)
        }
      } catch {
        if (active) setReady(false)
      } finally {
        pending = false
      }
    }
    check()
    const timer = setInterval(check, 30000)
    document.addEventListener('visibilitychange', check)
    return () => {
      active = false
      clearInterval(timer)
      document.removeEventListener('visibilitychange', check)
    }
  }, [])
  return (
    <footer>
      <div role="status">
        <i className={ready === undefined ? '' : ready ? 'Low' : 'Critical'} />
        {ready === undefined ? 'Checking API' : ready ? 'API ready' : 'API unavailable'}
      </div>
      <span>Engine {version ? 'v' + version : '—'}</span>
    </footer>
  )
}

export default function App() {
  const [light, toggle] = useState(() => {
    try {
      return localStorage.getItem('theme') === 'light'
    } catch {
      return false
    }
  })
  const [route, navigate] = useState(location.hash.slice(1))
  const [historyQuery, setHistoryQuery] = useState<HistoryQuery>({
    page: 1,
    filter: '',
    prefix: '',
  })
  const [preview, setPreview] = useState<Report>()
  const [scannerKey, resetScanner] = useState(0)
  useEffect(() => {
    document.documentElement.dataset.theme = light ? 'light' : 'dark'
    try {
      localStorage.setItem('theme', light ? 'light' : 'dark')
    } catch {
      /* The theme still works for this session. */
    }
  }, [light])
  useEffect(() => {
    function change() {
      const next = location.hash.slice(1)
      setPreview(undefined)
      navigate(next)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  function showReport(report: Report) {
    // Keep one preview in memory only. Reload and browser navigation use the stored report.
    const path = 'report/' + report.id
    history.pushState(null, '', '#' + path)
    setPreview(report)
    navigate(path)
  }
  const id = route.startsWith('report/') ? route.slice(7) : ''
  const page = id
    ? {
        key: 'report',
        title: 'Investigation Report',
        description: preview ? 'Scan complete' : 'Historical assessment',
      }
    : (pages.find((item) => item.key === route) ?? pages[0])
  useEffect(() => {
    document.title = page.title + ' · PhishTrace'
    window.scrollTo(0, 0)
    document.querySelector('h1')?.focus({ preventScroll: true })
  }, [route, page.title])
  return (
    <>
      <aside>
        <a className="brand" href="#overview">
          <img alt="" src="/mark.svg" />
          PhishTrace
        </a>
        <nav aria-label="Main">
          {pages.map(({ key, title, icon: Icon }) => (
            <a key={key} href={'#' + key} aria-current={page.key === key ? 'page' : undefined}>
              <Icon />
              {title}
            </a>
          ))}
        </nav>
        <Status />
      </aside>
      <main>
        <header className="flex justify-between items-center">
          <div>
            <h1 tabIndex={-1}>{page.title}</h1>
            <p>{page.description}</p>
          </div>
          <div className="flex items-center gap-3">
            <button
              className="theme"
              aria-label={light ? 'Switch to dark mode' : 'Switch to light mode'}
              onClick={() => toggle(!light)}
            >
              {light ? <Moon /> : <Sun />}
            </button>
            <a
              className="primary"
              href="#scanner"
              onClick={() => resetScanner((value) => value + 1)}
            >
              <Plus />
              New scan
            </a>
          </div>
        </header>
        {page.key === 'overview' && <Overview onReport={showReport} />}
        {page.key === 'scanner' && <Scanner key={scannerKey} onReport={showReport} />}
        {page.key === 'history' && <History query={historyQuery} onChange={setHistoryQuery} />}
        {page.key === 'activity' && <Activity />}
        {id && (preview ? <Investigation report={preview} /> : <HistoricalReport id={id} />)}
      </main>
    </>
  )
}
