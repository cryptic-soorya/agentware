import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { Badge } from './Badge'

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <section className="space-y-1">
      <h3 className="text-xs font-medium uppercase tracking-wider text-muted">{title}</h3>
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
    <article className="max-w-3xl space-y-5">
      <button type="button" onClick={onBack} className="text-xs text-muted hover:text-text">
        ← Library
      </button>
      <header className="space-y-1">
        <h1 className="text-lg font-semibold">{p.title}</h1>
        <p className="text-xs text-muted">
          {p.authors.join(', ')} · {p.source}:{p.external_id} · {p.status} · {p.stage}
          {p.pdf_url && (
            <>
              {' · '}
              <a className="text-accent hover:underline" href={p.pdf_url} target="_blank" rel="noreferrer">
                PDF
              </a>
            </>
          )}
        </p>
        {p.decision_reason && <p className="text-sm text-muted">Decision: {p.decision_reason}</p>}
      </header>

      {a ? (
        <>
          {a.abstract_only && (
            <p className="text-xs text-unverified">Analysed from the abstract only (no full text), so treat it with lower confidence.</p>
          )}
          {a.problem && (
            <section className="space-y-1">
              <h3 className="text-xs font-medium uppercase tracking-wider text-muted">Problem</h3>
              <p>{a.problem}</p>
            </section>
          )}
          {a.methodology && (
            <section className="space-y-1">
              <h3 className="text-xs font-medium uppercase tracking-wider text-muted">Methodology</h3>
              <p>{a.methodology}</p>
            </section>
          )}
          <List title="Key findings" items={a.key_findings} />
          <List title="Limitations" items={a.limitations} />
          <List title="Future work" items={a.future_work} />
          <List title="Datasets" items={a.datasets} />
          <List title="Metrics" items={a.metrics} />
          <p className="font-mono text-xs text-muted">model: {a.model_version ?? 'unknown'}</p>
        </>
      ) : (
        <>
          <p className="text-sm text-muted">No analysis stored for this paper.</p>
          {p.abstract && <p className="text-sm">{p.abstract}</p>}
        </>
      )}
      {claims.isError && <p className="text-xs text-muted">Could not load claims: {claims.error.message}</p>}
      {claims.data && claims.data.length > 0 && (
        <section className="space-y-3">
          <h3 className="text-xs font-medium uppercase tracking-wider text-muted">Claims</h3>
          {claims.data.map((c) => (
            <div key={c.id} className="space-y-1 rounded-md border border-border p-3">
              <p>{c.claim_text}</p>
              {c.confidence != null && <p className="font-mono text-xs text-muted">model confidence {Math.round(c.confidence * 100)}%</p>}
              {c.evidence.length === 0 && (
                <p className="flex items-center gap-2 text-xs text-muted"><Badge kind="unverified" /> no evidence quote stored</p>
              )}
              {c.evidence.map((e) => (
                <blockquote key={e.id} className="space-y-1 border-l-2 border-border pl-3 text-sm text-muted">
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
