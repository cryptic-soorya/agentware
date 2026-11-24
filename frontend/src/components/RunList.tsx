import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

export function RunList({ selected, onSelect }: { selected: number | null; onSelect: (id: number) => void }) {
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api.listRuns(20), refetchInterval: 1000 })

  return (
    <section className="space-y-2">
      <h2 className="text-xs font-medium uppercase tracking-wider text-muted">Runs</h2>
      {runs.data?.length === 0 && <p className="text-sm text-muted">No runs yet.</p>}
      <ul className="flex flex-wrap gap-2">
        {runs.data?.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              onClick={() => onSelect(r.id)}
              className={`rounded-md border px-2 py-1 font-mono text-xs ${
                r.id === selected ? 'border-accent text-text' : 'border-border text-muted hover:border-muted'
              }`}
            >
              #{r.id} {r.status}
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
