import { TONE_CHIP, TONE_DOT, type Tone } from '../labels'

// One small status pill used for run and paper status. Colour comes from the
// tone chosen in labels.ts; `live` adds a pulsing dot for work in progress.
export function Chip({ label, tone, live = false }: { label: string; tone: Tone; live?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 font-mono text-[11px] uppercase tracking-wider ${TONE_CHIP[tone]}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${TONE_DOT[tone]} ${live ? 'pulse' : ''}`} />
      {label}
    </span>
  )
}

export function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h2 className="eyebrow flex items-center gap-2"><span className="h-px w-4 bg-accent" />{children}</h2>
}
