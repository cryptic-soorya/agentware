// Plain-English names for the codes the backend sends. Display only: this file
// never decides anything, it just renames. Unknown codes fall through unchanged
// so a new backend value shows up as-is instead of breaking the page.

// The agent's pipeline, in order. Used by the progress stepper.
export const PIPELINE: { code: string; label: string; hint: string }[] = [
  { code: 'DISCOVER', label: 'Search', hint: 'Looking for new papers on arXiv' },
  { code: 'NORMALIZE', label: 'Clean up', hint: 'Putting every paper into one standard shape' },
  { code: 'DEDUPLICATE', label: 'Skip repeats', hint: 'Dropping papers already in the library' },
  { code: 'EVALUATE', label: 'Judge relevance', hint: 'Deciding which papers fit the mission' },
  { code: 'RETRIEVE', label: 'Fetch PDFs', hint: 'Downloading the papers worth reading' },
  { code: 'EXTRACT', label: 'Read text', hint: 'Pulling the text out of each PDF' },
  { code: 'ANALYZE', label: 'Analyse', hint: 'Summarising problem, method and findings' },
  { code: 'CLAIMS', label: 'Find claims', hint: 'Extracting claims and checking their quotes' },
  { code: 'COMPARE', label: 'Compare', hint: 'Comparing claims with the stored library' },
  { code: 'SYNTHESIZE', label: 'Write brief', hint: 'Drafting the reading brief' },
  { code: 'SAVE', label: 'Save', hint: 'Storing results' },
  { code: 'DELIVER', label: 'Deliver', hint: 'Handing over the brief' },
]

export type Tone = 'active' | 'good' | 'warn' | 'bad' | 'idle'

export function runStatus(status: string): { label: string; tone: Tone } {
  switch (status) {
    case 'COMPLETE':
    case 'COMPLETED':
      return { label: 'Finished', tone: 'good' }
    case 'STOPPED':
      return { label: 'Stopped', tone: 'warn' }
    case 'FAILED':
      return { label: 'Failed', tone: 'bad' }
    case 'IDLE':
      return { label: 'Starting', tone: 'idle' }
    default: {
      const step = PIPELINE.find((s) => s.code === status)
      return { label: step ? `Running · ${step.label}` : status, tone: 'active' }
    }
  }
}

export function paperStatus(status: string): { label: string; tone: Tone } {
  switch (status) {
    case 'ACTIVE':
      return { label: 'Kept', tone: 'good' }
    case 'DISCARDED':
      return { label: 'Discarded', tone: 'idle' }
    case 'FAILED':
      return { label: 'Failed', tone: 'bad' }
    default:
      return { label: status, tone: 'idle' }
  }
}

export function stageLabel(code: string): string {
  return PIPELINE.find((s) => s.code === code)?.label ?? (code === 'DISCOVERED' ? 'Discovered' : code)
}

export function eventKind(type: string): { label: string; tone: Tone } {
  switch (type) {
    case 'RUN_STARTED':
      return { label: 'Run started', tone: 'active' }
    case 'STATE_TRANSITION':
      return { label: 'Step', tone: 'idle' }
    case 'TOOL_CALL':
      return { label: 'Tool', tone: 'active' }
    case 'LLM_CALL':
      return { label: 'AI model', tone: 'active' }
    case 'DECISION':
      return { label: 'Decision', tone: 'good' }
    case 'GATE_BLOCK':
      return { label: 'Blocked by safety gate', tone: 'warn' }
    case 'STOP_REQUESTED':
      return { label: 'Stop requested', tone: 'warn' }
    case 'RUN_STOPPED':
      return { label: 'Run stopped', tone: 'warn' }
    case 'RUN_COMPLETED':
      return { label: 'Run finished', tone: 'good' }
    case 'ERROR':
      return { label: 'Error', tone: 'bad' }
    default:
      return { label: type, tone: 'idle' }
  }
}

// Shared colour classes per tone, so dots and chips agree everywhere.
export const TONE_TEXT: Record<Tone, string> = {
  active: 'text-accent',
  good: 'text-verified',
  warn: 'text-unverified',
  bad: 'text-bad',
  idle: 'text-muted',
}
export const TONE_DOT: Record<Tone, string> = {
  active: 'bg-accent',
  good: 'bg-verified',
  warn: 'bg-unverified',
  bad: 'bg-bad',
  idle: 'bg-muted',
}
export const TONE_CHIP: Record<Tone, string> = {
  active: 'border-accent/40 text-accent',
  good: 'border-verified/40 text-verified',
  warn: 'border-unverified/40 text-unverified',
  bad: 'border-bad/40 text-bad',
  idle: 'border-border text-muted',
}

export function elapsed(startIso: string, endIso: string | null, now = Date.now()): string {
  const end = endIso ? new Date(endIso).getTime() : now
  const s = Math.max(0, Math.round((end - new Date(startIso).getTime()) / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}
