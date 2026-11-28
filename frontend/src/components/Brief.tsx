import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { api, ApiError } from '../api/client'
import { Badge } from './Badge'

// The backend writes the brief as simple Markdown (headings, bullets, text).
// We render it as React elements, never as raw HTML, so hostile text from a
// paper is shown as text and cannot inject markup (CLAUDE.md rule 2).
// The labels in square brackets come from the backend's checks; we only
// swap them for the shared Badge so trust cues look the same everywhere.
function bullet(text: string): ReactNode {
  if (text.startsWith('[VERIFIED] ')) return <><Badge kind="verified" /> {text.slice(11)}</>
  if (text.startsWith('[UNVERIFIED] ')) return <><Badge kind="unverified" /> {text.slice(13)}</>
  if (text.startsWith('Potential ')) return <><Badge kind="potential" /> {text.slice(10)}</>
  return text
}

function render(md: string): ReactNode[] {
  const out: ReactNode[] = []
  let items: string[] = []
  const flush = () => {
    if (items.length === 0) return
    const list = items
    out.push(
      <ul key={`ul${out.length}`} className="space-y-1 pl-1">
        {list.map((t, i) => (
          <li key={i} className="text-sm">{bullet(t)}</li>
        ))}
      </ul>,
    )
    items = []
  }
  for (const line of md.split('\n')) {
    if (line.startsWith('- ')) {
      items.push(line.slice(2))
      continue
    }
    flush()
    const k = `l${out.length}`
    if (line.startsWith('### ')) out.push(<h4 key={k} className="pt-3 text-sm font-medium">{line.slice(4)}</h4>)
    else if (line.startsWith('## ')) out.push(<h3 key={k} className="pt-4 text-xs font-medium uppercase tracking-wider text-muted">{line.slice(3)}</h3>)
    else if (line.startsWith('# ')) out.push(<h2 key={k} className="text-base font-semibold">{line.slice(2)}</h2>)
    else if (line === '---') out.push(<hr key={k} className="border-border" />)
    else if (line.trim() !== '') out.push(<p key={k} className="text-sm text-muted">{line}</p>)
  }
  flush()
  return out
}

export function Brief({ runId }: { runId: number }) {
  const brief = useQuery({
    queryKey: ['brief', runId],
    queryFn: () => api.runBrief(runId),
    // A 404 just means "not written (yet)", so do not retry it.
    retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 2,
  })

  if (brief.isError) {
    const none = brief.error instanceof ApiError && brief.error.status === 404
    return <p className="text-sm text-muted">{none ? 'No brief for this run.' : `Could not load brief: ${brief.error.message}`}</p>
  }
  if (!brief.data) return <p className="text-sm text-muted">Loading brief…</p>
  return <section className="max-w-3xl space-y-2 rounded-md border border-border bg-surface p-4">{render(brief.data.content)}</section>
}
