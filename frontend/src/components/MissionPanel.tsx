import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'

export function MissionPanel({ onRunStarted }: { onRunStarted: (runId: number) => void }) {
  const qc = useQueryClient()
  const missions = useQuery({ queryKey: ['missions'], queryFn: api.listMissions })

  const [name, setName] = useState('')
  const [question, setQuestion] = useState('')
  const [keywords, setKeywords] = useState('')

  const create = useMutation({
    mutationFn: () =>
      api.createMission({
        name: name.trim(),
        research_question: question.trim(),
        // Comma-separated input only; the backend validates and bounds it.
        keywords: keywords.split(',').map((k) => k.trim()).filter(Boolean),
        relevance_threshold: 0.5,
      }),
    onSuccess: () => {
      setName('')
      setQuestion('')
      setKeywords('')
      qc.invalidateQueries({ queryKey: ['missions'] })
    },
  })

  const start = useMutation({
    mutationFn: (missionId: number) => api.startRun(missionId),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      onRunStarted(run.id)
    },
  })

  const input = 'w-full rounded-md border border-border bg-bg px-2 py-1.5 text-sm outline-none focus:border-accent'

  return (
    <section className="space-y-4">
      <h2 className="text-xs font-medium uppercase tracking-wider text-muted">Missions</h2>

      {missions.isError && <p className="text-sm text-muted">Could not load missions: {missions.error.message}</p>}
      {missions.data?.length === 0 && <p className="text-sm text-muted">No missions yet. Create one below.</p>}

      <ul className="space-y-2">
        {missions.data?.map((m) => (
          <li key={m.id} className="rounded-md border border-border bg-surface p-3">
            <div className="font-medium">{m.name}</div>
            <div className="mt-1 text-xs text-muted">{m.keywords.join(' · ') || 'no keywords'}</div>
            <button
              type="button"
              disabled={start.isPending || !m.active}
              onClick={() => start.mutate(m.id)}
              className="mt-2 rounded-md border border-border px-2 py-1 text-xs hover:border-accent disabled:opacity-40"
            >
              Run now
            </button>
          </li>
        ))}
      </ul>
      {start.isError && <p className="text-sm text-muted">Could not start run: {start.error.message}</p>}

      <form
        className="space-y-2 rounded-md border border-border p-3"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <input className={input} placeholder="Mission name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />
        <textarea className={input} placeholder="Research question" value={question} onChange={(e) => setQuestion(e.target.value)} required maxLength={2000} rows={3} />
        <input className={input} placeholder="Keywords, comma separated" value={keywords} onChange={(e) => setKeywords(e.target.value)} />
        <button type="submit" disabled={create.isPending} className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-bg disabled:opacity-40">
          Create mission
        </button>
        {create.isError && <p className="text-sm text-muted">Could not create: {create.error.message}</p>}
      </form>
    </section>
  )
}
