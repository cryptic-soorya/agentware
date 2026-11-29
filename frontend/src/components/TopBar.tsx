import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { View } from '../App'
import { runStatus } from '../labels'
import { Chip } from './Chip'

// Poll once a second: looks live in the demo, far simpler than SSE (plan.md).
const POLL_MS = 1000

const TABS: { id: View; label: string }[] = [
  { id: 'run', label: 'Research runs' },
  { id: 'library', label: 'Paper library' },
]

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
    <>
    <header className="sticky top-0 z-10 flex h-14 items-center justify-between border-b border-border bg-bg px-5">
      <div className="flex items-center gap-6">
        <span className="flex items-center gap-2 font-mono text-base font-bold tracking-[0.3em]">
          <span className="glow-accent grid h-6 w-6 place-items-center rounded-sm bg-accent text-xs font-bold text-bg">S</span>
          SYNAPSE
        </span>
        <nav className="flex gap-0.5 rounded-sm border border-border p-0.5" aria-label="Main">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              aria-current={t.id === view ? 'page' : undefined}
              onClick={() => onView(t.id)}
              className={`rounded-sm px-3 py-1 font-mono text-xs uppercase tracking-wider transition-colors ${t.id === view ? 'bg-accent font-semibold text-bg' : 'text-muted hover:text-text'}`}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </div>

      <div className="flex items-center gap-4">
        {runs.isError ? (
          <Chip label="Backend unreachable" tone="bad" />
        ) : active ? (
          <div className="flex items-center gap-3 text-xs text-muted">
            <Chip {...runStatus(active.status)} live />
            <span>
              Run #{active.id} · {active.papers_found} found · {active.papers_processed} read
              {active.errors > 0 && ` · ${active.errors} errors`}
            </span>
          </div>
        ) : (
          <span className="flex items-center gap-2 text-sm text-muted"><span className="h-1.5 w-1.5 rounded-full bg-muted" />Agent idle</span>
        )}
        {stop.isError && <span className="text-xs text-muted">Stop failed: {stop.error.message}</span>}
        <button
          type="button"
          disabled={!active || stop.isPending}
          onClick={() => active && stop.mutate(active.id)}
          title={active ? 'Stop the running agent immediately' : 'Nothing is running'}
          className="rounded-sm bg-kill px-4 py-1.5 text-sm font-semibold text-white font-mono uppercase tracking-wider shadow-[3px_3px_0_#7a1410] active:translate-x-[2px] active:translate-y-[2px] active:shadow-none disabled:cursor-not-allowed disabled:opacity-30 disabled:shadow-none"
        >
          Stop run
        </button>
      </div>
    </header>
    {active && <div className="live-strip" aria-hidden />}
    </>
  )
}
