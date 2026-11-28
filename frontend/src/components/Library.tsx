import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

// Kept and discarded papers both show up, with the reason: the library should
// prove the agent made decisions, not hide the ones it rejected.
export function Library({ onOpen }: { onOpen: (id: number) => void }) {
  const papers = useQuery({ queryKey: ['papers'], queryFn: () => api.listPapers(100), refetchInterval: 3000 })

  if (papers.isError) return <p className="text-sm text-muted">Could not load papers: {papers.error.message}</p>
  if (papers.data?.length === 0) return <p className="text-sm text-muted">No papers yet. Start a run to discover some.</p>

  return (
    <ul className="divide-y divide-border rounded-md border border-border bg-surface">
      {papers.data?.map((p) => (
        <li key={p.id}>
          <button type="button" onClick={() => onOpen(p.id)} className="w-full space-y-1 px-4 py-3 text-left hover:bg-bg">
            <div className="flex items-baseline justify-between gap-4">
              <span className="font-medium">{p.title}</span>
              <span className="shrink-0 font-mono text-xs text-muted">
                {p.status} · {p.stage}
                {p.relevance_score != null && ` · ${p.relevance_score.toFixed(2)}`}
              </span>
            </div>
            {p.decision_reason && <p className="line-clamp-2 text-xs text-muted">{p.decision_reason}</p>}
          </button>
        </li>
      ))}
    </ul>
  )
}
