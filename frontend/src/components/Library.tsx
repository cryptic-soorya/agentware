import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import type { Paper } from '../api/types'
import { paperStatus, stageLabel } from '../labels'
import { Chip } from './Chip'

// Kept and discarded papers both show up, with the reason: the library should
// prove the agent made decisions, not hide the ones it rejected.
export function Library({ onOpen }: { onOpen: (id: number) => void }) {
  const papers = useQuery({ queryKey: ['papers'], queryFn: () => api.listPapers(100), refetchInterval: 3000 })
  const missions = useQuery({ queryKey: ['missions'], queryFn: api.listMissions })

  if (papers.isError) return <p className="text-sm text-muted">Could not load papers: {papers.error.message}</p>
  if (papers.data?.length === 0) {
    return <p className="rounded-sm border border-dashed border-border p-6 text-sm text-muted">No papers yet. Start a run from the “Research runs” tab and the agent will fill this in.</p>
  }

  // Group by the mission that first found each paper. Order follows the missions
  // list; papers from before this link existed land in "Unassigned".
  const names = new Map((missions.data ?? []).map((m) => [m.id, m.name]))
  const byMission = new Map<number | null, Paper[]>()
  for (const p of papers.data ?? []) byMission.set(p.mission_id, [...(byMission.get(p.mission_id) ?? []), p])
  const groups = [...byMission].map(([id, list]) => ({ key: String(id), name: id == null ? 'Unassigned' : (names.get(id) ?? `Mission #${id}`), papers: list }))

  return (
    <div className="mx-auto max-w-4xl space-y-3">
      <div>
        <h1 className="font-mono text-2xl font-bold uppercase tracking-wider">Paper library</h1>
        <p className="text-xs text-muted">Every paper the agent looked at, including ones it rejected and why. Click a paper for its analysis and claims.</p>
      </div>
      {groups.map((g) => (
        <section key={g.key} className="space-y-2">
          <h2 className="flex items-baseline gap-2 font-mono text-sm font-bold uppercase tracking-wider text-accent">
            {g.name}
            <span className="text-xs font-normal text-muted">{g.papers.length} {g.papers.length === 1 ? 'paper' : 'papers'}</span>
          </h2>
      <ul className="divide-y divide-border overflow-hidden rounded-sm border border-border bg-surface">
        {g.papers.map((p) => (
          <li key={p.id}>
            <button type="button" onClick={() => onOpen(p.id)} className="w-full space-y-1.5 px-4 py-3 text-left hover:bg-hover">
              <div className="flex items-start justify-between gap-4">
                <span className="font-serif text-[15px] font-medium leading-snug">{p.title}</span>
                <div className="flex shrink-0 items-center gap-2">
                  {p.relevance_score != null && (
                    <span className="font-mono text-xs text-accent" title="How relevant the agent judged this paper (0 to 100%)">
                      {Math.round(p.relevance_score * 100)}%
                    </span>
                  )}
                  <Chip {...paperStatus(p.status)} />
                </div>
              </div>
              <p className="text-xs text-muted">
                {p.authors.slice(0, 3).join(', ')}
                {p.authors.length > 3 && ' et al.'} · stopped at: {stageLabel(p.stage)}
              </p>
              {p.decision_reason && <p className="line-clamp-2 text-xs text-muted">Why: {p.decision_reason}</p>}
            </button>
          </li>
        ))}
      </ul>
        </section>
      ))}
    </div>
  )
}
