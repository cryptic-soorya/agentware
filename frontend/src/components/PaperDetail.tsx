import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { paperStatus, stageLabel } from '../labels'
import { Badge } from './Badge'
import { Chip } from './Chip'

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <section className="space-y-1">
      <h3 className="eyebrow font-sans">{title}</h3>
      <ul className="list-disc space-y-1 pl-5">
        {items.map((t, i) => (
          <li key={i}>{t}</li>
        ))}
      </ul>
    </section>
  )
}

export function PaperDetail({ id, onBack }: { id: number; onBack: () => void }) {
  const paper = useQuery({ queryKey: ['paper', id], queryFn: () => api.getPaper(id) })
  const claims = useQuery({ queryKey: ['claims', id], queryFn: () => api.paperClaims(id) })

  if (paper.isError) return <p className="text-sm text-muted">Could not load paper: {paper.error.message}</p>
  if (!paper.data) return <p className="text-sm text-muted">Loading…</p>
  const p = paper.data
  const a = p.analysis

  return (
    <article className="mx-auto max-w-3xl space-y-6 font-serif text-[15px] leading-relaxed">
      <button type="button" onClick={onBack} className="font-sans text-xs text-muted hover:text-accent">
        ← Back to library
      </button>
      <header className="space-y-1">
        <h1 className="font-serif text-3xl font-semibold leading-tight tracking-tight">{p.title}</h1>
        <p className="text-xs text-muted">
          {p.authors.join(', ')} · {p.source}:{p.external_id}
          {p.pdf_url && (
            <>
              {' · '}
              <a className="text-accent hover:underline" href={p.pdf_url} target="_blank" rel="noreferrer">
                PDF
              </a>
            </>
          )}
        </p>
        <div className="flex items-center gap-2 pt-1 text-xs text-muted">
          <Chip {...paperStatus(p.status)} />
          <span>Reached: {stageLabel(p.stage)}</span>
        </div>
        {p.decision_reason && <p className="text-sm text-muted">Why the agent decided this: {p.decision_reason}</p>}
      </header>

      {a ? (
        <>
          {a.abstract_only && (
            <p className="text-xs text-unverified">Analysed from the abstract only (no full text), so treat it with lower confidence.</p>
          )}
          {a.problem && (
            <section className="space-y-1">
              <h3 className="eyebrow font-sans">Problem</h3>
              <p>{a.problem}</p>
            </section>
          )}
          {a.methodology && (
            <section className="space-y-1">
              <h3 className="eyebrow font-sans">Methodology</h3>
              <p>{a.methodology}</p>
            </section>
          )}
          <List title="Key findings" items={a.key_findings} />
          <List title="Limitations" items={a.limitations} />
          <List title="Future work" items={a.future_work} />
          <List title="Datasets" items={a.datasets} />
          <List title="Metrics" items={a.metrics} />
          <p className="font-mono text-xs text-muted">Analysed by {a.model_version ?? 'an unknown model'}</p>
        </>
      ) : (
        <>
          <p className="text-sm text-muted">The agent did not analyse this paper (it may have been discarded). Abstract below.</p>
          {p.abstract && <p className="text-sm">{p.abstract}</p>}
        </>
      )}
      {claims.isError && <p className="text-xs text-muted">Could not load claims: {claims.error.message}</p>}
      {claims.data && claims.data.length > 0 && (
        <section className="space-y-3">
          <h3 className="eyebrow font-sans">Claims and their evidence</h3>
          {claims.data.map((c) => (
            <div key={c.id} className="space-y-2 rounded-sm border border-border bg-surface p-4">
              <p>{c.claim_text}</p>
              {c.confidence != null && <p className="font-mono text-xs text-muted">the model’s own confidence: {Math.round(c.confidence * 100)}%</p>}
              {c.evidence.length === 0 && (
                <p className="flex items-center gap-2 text-xs text-muted"><Badge kind="unverified" /> no supporting quote found</p>
              )}
              {c.evidence.map((e) => (
                <blockquote key={e.id} className="space-y-1 border-l-2 border-accent/50 pl-3 text-sm italic text-muted">
                  <Badge kind={e.verification_status === 'VERIFIED' ? 'verified' : 'unverified'} />
                  <p>“{e.excerpt}”</p>
                </blockquote>
              ))}
            </div>
          ))}
        </section>
      )}
    </article>
  )
}
