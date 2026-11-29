import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { TONE_DOT, TONE_TEXT, eventKind, stageLabel } from '../labels'
import { RunHeader } from './RunHeader'
import { SectionTitle } from './Chip'

export function Trace({ runId }: { runId: number }) {
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId),
    refetchInterval: (q) => (q.state.data?.finished_at ? false : 1000),
  })
  const [hideRoutine, setHideRoutine] = useState(false)
  const finished = run.data?.finished_at != null
  const events = useQuery({
    queryKey: ['events', runId],
    queryFn: () => api.runEvents(runId),
    refetchInterval: finished ? false : 1000,
  })

  // Polling stops the moment the run is finished, but the last events (the
  // final stage, RUN_FINISHED) are often written between the previous poll
  // and that moment. One more fetch on the transition closes the gap.
  const refetchEvents = events.refetch
  useEffect(() => {
    if (finished) void refetchEvents()
  }, [finished, refetchEvents])

  // Routine step changes are noise when scanning for problems; the progress
  // bar above already shows them. Hiding is a view choice, data is untouched.
  const shown = events.data?.filter((e) => !(hideRoutine && e.event_type === 'STATE_TRANSITION'))

  return (
    <div className="space-y-6">
      {run.data && <RunHeader run={run.data} />}

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <SectionTitle>Activity log</SectionTitle>
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" checked={hideRoutine} onChange={(e) => setHideRoutine(e.target.checked)} />
            Hide routine steps
          </label>
        </div>

        {events.isError && <p className="text-sm text-muted">Could not load events: {events.error.message}</p>}
        {events.data?.length === 0 && <p className="text-sm text-muted">Waiting for the agent’s first action…</p>}

        <ol className="divide-y divide-border overflow-hidden rounded-sm border border-border bg-surface">
          {shown?.map((e) => {
            const k = eventKind(e.event_type)
            const where = [e.step && stageLabel(e.step), e.tool_name].filter(Boolean).join(' · ')
            return (
              <li key={e.id} className="flex gap-3 px-4 py-2.5 hover:bg-hover">
                <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${TONE_DOT[k.tone]}`} />
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
                    <span className={`font-medium ${TONE_TEXT[k.tone]}`}>{k.label}</span>
                    {where && <span className="text-xs text-muted">{where}</span>}
                    {e.status && e.status.toLowerCase() !== 'ok' && <span className="text-xs text-muted">({e.status.toLowerCase()})</span>}
                  </div>
                  {e.message && <p className="break-words text-sm">{e.message}</p>}
                  {Object.keys(e.metadata).length > 0 && (
                    <details className="text-xs text-muted">
                      <summary className="cursor-pointer hover:text-text">Technical details</summary>
                      <pre className="mt-1 whitespace-pre-wrap font-mono">{JSON.stringify(e.metadata, null, 2)}</pre>
                    </details>
                  )}
                </div>
                <div className="shrink-0 text-right font-mono text-[11px] text-muted tabular-nums">
                  <div>{new Date(e.timestamp).toLocaleTimeString()}</div>
                  {e.duration_ms != null && <div>{e.duration_ms} ms</div>}
                </div>
              </li>
            )
          })}
        </ol>
      </section>
    </div>
  )
}
