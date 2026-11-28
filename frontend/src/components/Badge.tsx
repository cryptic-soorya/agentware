// The three trust cues from docs/UI.md, used identically everywhere.
// The component only picks colours; whether something IS verified is decided
// by the backend and passed in (the frontend holds no business logic).
type Kind = 'verified' | 'unverified' | 'potential'

const STYLE: Record<Kind, string> = {
  verified: 'border-verified/40 text-verified',
  unverified: 'border-unverified/40 text-unverified',
  potential: 'border-potential/40 text-potential',
}

const LABEL: Record<Kind, string> = { verified: 'Verified', unverified: 'Unverified', potential: 'Potential' }

export function Badge({ kind, confidence }: { kind: Kind; confidence?: number | null }) {
  return (
    <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-xs ${STYLE[kind]}`}>
      {LABEL[kind]}
      {confidence != null && <span className="ml-1 font-mono">{Math.round(confidence * 100)}%</span>}
    </span>
  )
}
