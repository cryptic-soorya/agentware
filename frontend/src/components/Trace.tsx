import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { api } from '../api/client'

export function Trace({ runId }: { runId: number }) {
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.getRun(runId),
    refetchInterval: (q) => (q.state.data?.finished_at ? false : 1000),
  })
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

  return (
    <section className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-xs font-medium uppercase tracking-wider text-muted">Trace · run #{runId}</h2>
        {run.data && (
          <span className="font-mono text-xs text-muted">
            {run.data.status} · {run.data.llm_calls} LLM calls · {run.data.tokens_used} tokens
          </span>
        )}
      </div>

      {events.isError && <p className="text-sm text-muted">Could not load events: {events.error.message}</p>}
      {events.data?.length === 0 && <p className="text-sm text-muted">No events yet.</p>}

      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full font-mono text-xs">
          <thead className="bg-surface text-left text-muted">
            <tr>
              <th className="px-2 py-1.5">Time</th>
              <th className="px-2 py-1.5">Type</th>
              <th className="px-2 py-1.5">Step / tool</th>
              <th className="px-2 py-1.5">Status</th>
              <th className="px-2 py-1.5">ms</th>
              <th className="px-2 py-1.5">Message</th>
            </tr>
          </thead>
          <tbody>
            {events.data?.map((e) => (
              <tr key={e.id} className="border-t border-border align-top">
                <td className="whitespace-nowrap px-2 py-1 text-muted">{new Date(e.timestamp).toLocaleTimeString()}</td>
                <td className="px-2 py-1">{e.event_type}</td>
                <td className="px-2 py-1 text-muted">{[e.step, e.tool_name].filter(Boolean).join(' / ')}</td>
                <td className="px-2 py-1">{e.status}</td>
                <td className="px-2 py-1 text-muted">{e.duration_ms ?? ''}</td>
                <td className="px-2 py-1">
                  {e.message}
                  {Object.keys(e.metadata).length > 0 && (
                    <details className="text-muted">
                      <summary className="cursor-pointer">details</summary>
                      <pre className="whitespace-pre-wrap">{JSON.stringify(e.metadata, null, 2)}</pre>
                    </details>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
