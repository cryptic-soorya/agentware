import type { Run } from '../api/types'
import { PIPELINE, elapsed, runStatus } from '../labels'
import { Chip } from './Chip'

// Big counts (tokens reach tens of thousands) are shortened to "25.7k" so they
// always fit the tile; the exact number stays available on hover.
function compact(n: number): string {
  return n >= 10_000 ? new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(n) : n.toLocaleString()
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="min-w-0 rounded-sm border border-border bg-surface px-3.5 py-3">
      <div className="whitespace-nowrap font-mono text-2xl font-bold tabular-nums text-accent" title={value.toLocaleString()}>{compact(value)}</div>
      <div className="eyebrow mt-1">{label}</div>
    </div>
  )
}

// Shows where the agent is in its fixed pipeline. The stage is just the run's
// status code looked up in PIPELINE; nothing is computed or guessed here.
export function RunHeader({ run }: { run: Run }) {
  const st = runStatus(run.status)
  const idx = PIPELINE.findIndex((s) => s.code === run.status)
  const done = run.status === 'COMPLETE' || run.status === 'COMPLETED'
  const current = idx >= 0 ? PIPELINE[idx] : null

  return (
    <section className="bracket space-y-4 rounded-sm border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-mono text-xl font-bold uppercase tracking-wider">Run #{run.id}</h2>
        <Chip {...st} live={run.finished_at === null} />
        <span className="text-xs text-muted">{elapsed(run.started_at, run.finished_at)} elapsed</span>
      </div>

      {current && <p className="text-sm text-muted">{current.hint}…</p>}
      {run.status === 'STOPPED' && <p className="text-sm text-unverified">Stopped{run.stopped_reason ? `: ${run.stopped_reason}` : ' by the kill switch'}. Work done so far is kept.</p>}

      <ol className="flex gap-1" aria-label="Pipeline progress">
        {PIPELINE.map((s, i) => {
          const state = done || (idx >= 0 && i < idx) ? 'done' : i === idx ? 'now' : 'todo'
          return (
            <li key={s.code} className="min-w-0 flex-1" title={s.hint}>
              <div className={`h-1.5 rounded-none ${state === 'done' ? 'bg-verified' : state === 'now' ? 'scan' : 'bg-border'}`} />
              <div className={`mt-1.5 truncate text-[11px] ${state === 'now' ? 'text-text' : 'text-muted'}`}>{s.label}</div>
            </li>
          )
        })}
      </ol>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Stat label="Papers found" value={run.papers_found} />
        <Stat label="Papers read" value={run.papers_processed} />
        <Stat label="Errors" value={run.errors} />
        <Stat label="AI calls" value={run.llm_calls} />
        <Stat label="Tokens used" value={run.tokens_used} />
      </div>
    </section>
  )
}
