import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import { SectionTitle } from './Chip'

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

  const input = 'w-full rounded-sm border border-border bg-bg px-2.5 py-2 text-sm outline-none placeholder:text-muted/60 focus:border-accent '

  return (
    <section className="space-y-4">
      <SectionTitle>Your missions</SectionTitle>
      <p className="text-xs text-muted">A mission is a research topic the agent watches on arXiv. Press “Run now” to check for new papers.</p>

      {missions.isError && <p className="text-sm text-muted">Could not load missions: {missions.error.message}</p>}
      {missions.data?.length === 0 && <p className="text-sm text-muted">No missions yet. Fill in the form below to create your first one.</p>}

      <ul className="space-y-2">
        {missions.data?.map((m) => (
          <li key={m.id} className="rounded-sm border border-border bg-surface p-4">
            <div className="font-medium">{m.name}</div>
            <p className="mt-1 line-clamp-2 text-xs text-muted">{m.research_question}</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {m.keywords.map((k) => (
                <span key={k} className="rounded-sm border border-border bg-bg px-2 py-0.5 font-mono text-[11px] text-muted">{k}</span>
              ))}
            </div>
            <button
              type="button"
              disabled={start.isPending || !m.active}
              onClick={() => start.mutate(m.id)}
              className="mt-3 rounded-sm bg-accent px-3 py-1.5 text-xs font-mono font-bold uppercase tracking-wider text-bg shadow-[3px_3px_0_rgb(0_229_255/0.35)] hover:translate-x-px hover:translate-y-px hover:shadow-[2px_2px_0_rgb(0_229_255/0.35)] disabled:opacity-40 disabled:shadow-none"
            >
              {start.isPending ? 'Starting…' : 'Run now'}
            </button>
          </li>
        ))}
      </ul>
      {start.isError && <p className="text-sm text-muted">Could not start run: {start.error.message}</p>}

      <form
        className="space-y-3 rounded-sm border border-dashed border-border p-4"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <p className="eyebrow">New mission</p>
        <input className={input} aria-label="Mission name" placeholder="Name, e.g. Agent safety" value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />
        <textarea className={input} aria-label="Research question" placeholder="What do you want to learn? e.g. How are LLM agents attacked through prompt injection?" value={question} onChange={(e) => setQuestion(e.target.value)} required maxLength={2000} rows={3} />
        <input className={input} aria-label="Keywords" placeholder="Keywords, separated by commas" value={keywords} onChange={(e) => setKeywords(e.target.value)} />
        <button type="submit" disabled={create.isPending} className="w-full rounded-sm border border-accent px-3 py-1.5 font-mono text-xs uppercase tracking-wider text-accent hover:bg-accent hover:text-bg disabled:opacity-40">
          {create.isPending ? 'Creating…' : 'Create mission'}
        </button>
        {create.isError && <p className="text-sm text-muted">Could not create: {create.error.message}</p>}
      </form>
    </section>
  )
}
