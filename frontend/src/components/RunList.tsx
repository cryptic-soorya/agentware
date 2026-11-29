import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { elapsed, runStatus } from '../labels'
import { Chip, SectionTitle } from './Chip'

export function RunList({ selected, onSelect }: { selected: number | null; onSelect: (id: number) => void }) {
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api.listRuns(20), refetchInterval: 1000 })
  const missions = useQuery({ queryKey: ['missions'], queryFn: api.listMissions })
  const nameOf = (id: number) => missions.data?.find((m) => m.id === id)?.name ?? `Mission ${id}`

  return (
    <section className="space-y-2">
      <SectionTitle>Recent runs</SectionTitle>
      {runs.data?.length === 0 && <p className="text-sm text-muted">No runs yet. Press “Run now” on a mission to start one.</p>}
      <ul className="flex gap-2 overflow-x-auto pb-1">
        {runs.data?.map((r) => (
          <li key={r.id} className="shrink-0">
            <button
              type="button"
              onClick={() => onSelect(r.id)}
              aria-pressed={r.id === selected}
              className={`w-52 space-y-1.5 rounded-sm border p-3 text-left transition-colors ${
                r.id === selected ? 'border-accent bg-raised shadow-[3px_3px_0_var(--color-accent)]' : 'border-border bg-surface hover:bg-hover'
              }`}
            >
              <div className="truncate text-sm font-medium">{nameOf(r.mission_id)}</div>
              <Chip {...runStatus(r.status)} live={r.finished_at === null} />
              <div className="font-mono text-[11px] text-muted">
                Run #{r.id} · {elapsed(r.started_at, r.finished_at)}
              </div>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
