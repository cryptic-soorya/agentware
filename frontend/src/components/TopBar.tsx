import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'

// Poll once a second: looks live in the demo, far simpler than SSE (plan.md).
const POLL_MS = 1000

import type { View } from '../App'

export function TopBar({ view, onView }: { view: View; onView: (v: View) => void }) {
  const qc = useQueryClient()
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api.listRuns(10), refetchInterval: POLL_MS })

  // "Active" is whatever the API says has not finished; no status list here.
  const active = runs.data?.find((r) => r.finished_at === null)

  // No confirm dialog on purpose: a stop must be instant (docs/UI.md, rule 10).
  const stop = useMutation({
    mutationFn: (id: number) => api.stopRun(id),
    onSettled: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  })

  return (
    <header className="flex h-12 items-center justify-between border-b border-border bg-surface px-4">
      <div className="flex items-center gap-4">
        <span className="font-semibold tracking-wide">SYNAPSE</span>
        <nav className="flex gap-1">
          {(['run', 'library'] as const).map((v) => (
            <button
              key={v}
              type="button"
              onClick={() => onView(v)}
              className={`rounded px-2 py-1 text-xs capitalize ${v === view ? 'bg-bg text-text' : 'text-muted hover:text-text'}`}
            >
              {v}
            </button>
          ))}
        </nav>
        {runs.isError ? (
          <span className="text-muted">Backend unreachable</span>
        ) : active ? (
          <span className="font-mono text-xs text-muted">
            run #{active.id} · {active.status} · {active.papers_found} found · {active.papers_processed} processed ·{' '}
            {active.errors} errors
          </span>
        ) : (
          <span className="text-muted">Idle</span>
        )}
      </div>
      <div className="flex items-center gap-3">
        {stop.isError && <span className="text-xs text-muted">Stop failed: {stop.error.message}</span>}
        <button
          type="button"
          disabled={!active || stop.isPending}
          onClick={() => active && stop.mutate(active.id)}
          className="rounded-md bg-kill px-3 py-1.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-30"
        >
          Stop
        </button>
      </div>
    </header>
  )
}
