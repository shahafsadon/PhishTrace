import { useState } from 'react'
import { Identifier } from './shared'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { api, type Report } from './api'
import { Scanner } from './Scanner'
import { Investigation } from './Report'
import { History, type HistoryQuery } from './History'
import { Overview } from './Overview'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const report: Report = {
  id: 'd9b84c90-d221-4625-a574-c454ed1d876e',
  created_at: '2026-01-01T12:00:00Z',
  engine_version: '1.1',
  duration_ms: 3,
  classification: 'Low',
  score: 0,
  summary: 'Review the message.',
  limitations: [],
  findings: [
    {
      rule_id: 'test',
      title: 'Test signal',
      category: 'Links',
      points: 0,
      explanation: 'A test explanation.',
      evidence: '<img src=x>',
    },
  ],
}

it.each([
  ['wrong.pdf', 1, /Choose an/],
  ['empty.txt', 0, /empty/],
  ['oversized.eml', 2097153, /exceeds/],
])('blocks invalid upload %s', (name, size, warning) => {
  render(<Scanner onReport={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Email file'), {
    target: { files: [new File([new Uint8Array(size)], name)] },
  })
  expect(screen.getByRole('alert').textContent).toMatch(warning)
  expect(screen.queryByText('Scan email')).toBeNull()
})

it('submits a dropped file once and passes the original response to the report', async () => {
  const upload = vi.spyOn(api, 'upload')
  let finish!: (value: Report) => void
  upload.mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  const show = vi.fn()
  render(<Scanner onReport={show} />)
  const file = new File(['sample'], 'MAIL.EML')
  fireEvent.drop(screen.getByText('browse'), { dataTransfer: { files: [file] } })
  const button = screen.getByText('Scan email')
  fireEvent.click(button)
  fireEvent.click(button)
  expect(upload).toHaveBeenCalledExactlyOnceWith(file)
  expect(screen.getByText('Scanning…')).toBeTruthy()
  finish(report)
  await waitFor(() => expect(show).toHaveBeenCalledWith(report))
})

it('allows replacing and removing the upload after an API failure', async () => {
  vi.spyOn(api, 'upload').mockRejectedValue(new Error('Database unavailable'))
  const user = userEvent.setup()
  render(<Scanner onReport={vi.fn()} />)
  const input = screen.getByLabelText('Email file')
  await user.upload(input, new File(['sample'], 'sample.txt'))
  await user.click(screen.getByText('Scan email'))
  expect((await screen.findByRole('alert')).textContent).toContain('Database unavailable')
  await user.upload(input, new File(['test'], 'second.eml'))
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByText('second.eml')).toBeTruthy()
  await user.click(screen.getByLabelText('Remove file'))
  expect(screen.queryByText('Scan email')).toBeNull()
})

it('renders preview as text, flags zero points and suppresses evidence on historical views', () => {
  const { container, rerender } = render(<Investigation report={report} />)
  expect(screen.getByText('<img src=x>')).toBeTruthy()
  expect(container.querySelector('img')).toBeNull()
  expect(screen.getByText(/0 pts/)).toBeTruthy()
  rerender(<Investigation report={report} historical />)
  expect(screen.queryByText('<img src=x>')).toBeNull()
  expect(screen.getByText(/not retained/)).toBeTruthy()
})

it('uses API pagination and resets the page when severity changes', async () => {
  const scans = vi.spyOn(api, 'scans').mockImplementation(async (page, page_size, filter) => ({
    page,
    page_size,
    items: filter ? [] : [report],
    total: filter ? 0 : 12,
  }))
  const user = userEvent.setup()
  render(<HistoryHarness />)
  await user.click(await screen.findByLabelText('Next page'))
  expect(scans).toHaveBeenLastCalledWith(2, 10, '', '')
  await user.selectOptions(screen.getByRole('combobox'), 'High')
  expect(scans).toHaveBeenLastCalledWith(1, 10, 'High', '')
  expect(await screen.findByText(/No matching scans/)).toBeTruthy()
})

it('renders empty stats with no fabricated average or percentages', async () => {
  vi.spyOn(api, 'scans').mockResolvedValue({ page: 1, page_size: 5, total: 0, items: [] })
  const data = {
    total: 0,
    counts: { High: 0, Medium: 0, Low: 0, Critical: 0 },
    engine_version: '1.1',
    average_duration_ms: null,
  }
  vi.spyOn(api, 'stats').mockResolvedValue(data)
  const { container } = render(<Overview onReport={vi.fn()} />)
  expect(await screen.findByText(/No matching scans/)).toBeTruthy()
  expect(screen.getByText('—')).toBeTruthy()
  expect(container.textContent).not.toMatch(/NaN|%/)
})

function HistoryHarness() {
  const [query, onChange] = useState<HistoryQuery>({ page: 1, prefix: '', filter: '' })
  return <History query={query} onChange={onChange} />
}

it('submits only valid prefixes, retains severity and clears search', async () => {
  const scans = vi
    .spyOn(api, 'scans')
    .mockResolvedValue({ page: 1, page_size: 10, items: [], total: 0 })
  const user = userEvent.setup()
  render(<HistoryHarness />)
  const input = screen.getByLabelText('Scan ID')
  await user.selectOptions(screen.getByRole('combobox'), 'Critical')
  await user.type(input, 'bad%{Enter}')
  expect(screen.getByRole('alert')).toBeTruthy()
  expect(scans).toHaveBeenCalledTimes(2)
  await user.clear(input)
  await user.type(input, 'D9B84C90-D{Enter}')
  expect(scans).toHaveBeenLastCalledWith(1, 10, 'Critical', 'd9b84c90-d')
  expect(await screen.findByText(/No scans match/)).toBeTruthy()
  await user.click(screen.getByLabelText('Clear search'))
  expect(scans).toHaveBeenLastCalledWith(1, 10, 'Critical', '')
})

it('copies the complete identifier while showing the short form', async () => {
  const user = userEvent.setup()
  render(<Identifier id={report.id} short />)
  expect(screen.getByText(report.id.slice(0, 8)).title).toBe(report.id)
  await user.click(screen.getByLabelText('Copy ' + report.id))
  expect(await navigator.clipboard.readText()).toBe(report.id)
  expect(screen.getByRole('status').textContent).toBe('Copied full ID')
})

it('uses the API scoring note on historical findings and never infers a cap', () => {
  const scoring_note = 'Other findings reached the 25-point Links limit.'
  const { rerender } = render(
    <Investigation
      report={{ ...report, findings: [{ ...report.findings[0], scoring_note }] }}
      historical
    />,
  )
  expect(screen.getByText(scoring_note)).toBeTruthy()
  expect(screen.getByText('Back to History').getAttribute('href')).toBe('#history')
  rerender(<Investigation report={report} historical />)
  expect(screen.getByText('This finding added no points.')).toBeTruthy()
})

it('shows the capability guide only on the dedicated scanner', () => {
  const { rerender } = render(<Scanner onReport={vi.fn()} />)
  for (const title of [
    'Sender Analysis',
    'URL Inspection',
    'Social Engineering',
    'Attachment Analysis',
  ]) {
    expect(screen.getByRole('heading', { name: title })).toBeTruthy()
  }
  rerender(<Scanner compact onReport={vi.fn()} />)
  expect(screen.queryByText('Sender Analysis')).toBeNull()
})
