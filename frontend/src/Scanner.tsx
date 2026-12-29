import { useRef, useState } from 'react'
import {
  UserRoundCheck,
  Link2,
  MessagesSquare,
  Paperclip,
  CircleArrowUp,
  FileText,
  LoaderCircle,
  Mail,
  ScanLine,
  X,
} from 'lucide-react'
import { api, type Report } from './api'

const capabilities = [
  {
    title: 'Sender Analysis',
    icon: UserRoundCheck,
    description: 'Checks for lookalike domains and mismatched reply addresses.',
  },
  {
    title: 'URL Inspection',
    icon: Link2,
    description: 'Checks link labels and destinations without opening them.',
  },
  {
    title: 'Social Engineering',
    icon: MessagesSquare,
    description: 'Flags urgent requests for credentials or payments.',
  },
  {
    title: 'Attachment Analysis',
    icon: Paperclip,
    description: 'Checks filenames for risky or disguised extensions.',
  },
]

function validate(files: FileList) {
  if (files.length !== 1) return 'Select one email at a time.'
  const file = files[0]
  if (!/^.+\.(eml|txt)$/i.test(file.name)) return 'Choose an .eml or .txt file.'
  if (file.size === 0) return 'This file is empty. Choose a different email.'
  if (file.size > 2 * 1024 * 1024) return 'This file exceeds the 2 MiB limit.'
}

export function Scanner({
  onReport,
  compact = false,
}: {
  onReport: (report: Report) => void
  compact?: boolean
}) {
  const input = useRef<HTMLInputElement>(null)
  const [file, select] = useState<File>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [drag, highlight] = useState(false)
  function choose(files: FileList) {
    if (busy || !files.length) return
    const issue = validate(files)
    select(issue ? undefined : files[0])
    setError(issue ?? '')
  }
  async function submit() {
    if (!file || busy) return
    setBusy(true)
    setError('')
    try {
      onReport(await api.upload(file))
    } catch (error) {
      setError((error as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className={'panel scanner ' + (compact ? '' : 'dedicated')} aria-busy={busy}>
      <h2>Scan an email</h2>
      <input
        hidden
        ref={input}
        type="file"
        accept=".txt,.eml"
        aria-label="Email file"
        onChange={(event) => {
          if (event.target.files) choose(event.target.files)
          event.target.value = ''
        }}
      />
      <div
        className={'dropzone ' + (drag ? 'drag' : '')}
        onDragOver={(event) => {
          event.preventDefault()
          if (!busy) highlight(true)
        }}
        onDragLeave={() => highlight(false)}
        onDrop={(event) => {
          event.preventDefault()
          highlight(false)
          choose(event.dataTransfer.files)
        }}
      >
        {file ? (
          <>
            <div className="file flex items-center gap-3">
              <FileText />
              <div>
                <strong>{file.name}</strong>
                <small>{file.size.toLocaleString()} bytes</small>
              </div>
              <button
                aria-label="Remove file"
                disabled={busy}
                onClick={() => {
                  select(undefined)
                  setError('')
                }}
              >
                <X />
              </button>
            </div>
            <div className="flex gap-4 items-center">
              <button disabled={busy} className="link" onClick={() => input.current?.click()}>
                Replace
              </button>
              <button disabled={busy} className="primary" onClick={submit}>
                {busy ? (
                  <>
                    <LoaderCircle className="animate-spin" />
                    Scanning…
                  </>
                ) : (
                  <>
                    <ScanLine />
                    Scan email
                  </>
                )}
              </button>
            </div>
          </>
        ) : (
          <button className="browse" onClick={() => input.current?.click()}>
            <span className="envelope">
              <Mail />
              <CircleArrowUp />
            </span>
            <span>
              Drop an email here or <u>browse</u>
            </span>
            <small>.eml or .txt · Max 2 MiB</small>
          </button>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!compact && (
        <>
          <p className="note">
            Only the assessment and activity are saved. Email contents, filenames and evidence are
            excluded from history.
          </p>
          <ul className="capabilities">
            {capabilities.map(({ title, icon: Icon, description }) => (
              <li key={title}>
                <Icon />
                <h3>{title}</h3>
                <p>{description}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
