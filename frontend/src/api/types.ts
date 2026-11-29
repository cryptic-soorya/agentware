// Mirrors backend/app/api/routes.py field for field. If the backend model
// changes, update this file; the frontend must not invent or derive data.

export interface Mission {
  id: number
  name: string
  research_question: string
  keywords: string[]
  relevance_threshold: number
  active: boolean
  created_at: string
}

export interface MissionIn {
  name: string
  research_question: string
  keywords: string[]
  relevance_threshold: number
}

export interface Run {
  id: number
  mission_id: number
  trigger_type: string
  status: string
  stop_requested: boolean
  stopped_reason: string | null
  started_at: string
  finished_at: string | null
  papers_found: number
  papers_processed: number
  errors: number
  llm_calls: number
  tokens_used: number
}

export interface RunEvent {
  id: number
  timestamp: string
  event_type: string
  step: string | null
  tool_name: string | null
  message: string | null
  status: string | null
  duration_ms: number | null
  metadata: Record<string, unknown>
}

export interface StopResult {
  run_id: number
  already_stopped: boolean
  latency_ms: number
  cancelled_tasks: number
  stuck_tasks: number
}

export interface Paper {
  id: number
  mission_id: number | null
  external_id: string
  source: string
  title: string
  abstract: string | null
  authors: string[]
  publication_date: string | null
  pdf_url: string | null
  relevance_score: number | null
  decision_reason: string | null
  stage: string
  status: string
  created_at: string
}

export interface Analysis {
  problem: string | null
  methodology: string | null
  key_findings: string[]
  limitations: string[]
  future_work: string[]
  datasets: string[]
  metrics: string[]
  abstract_only: boolean
  model_version: string | null
  created_at: string
}

export interface PaperDetail extends Paper {
  analysis: Analysis | null
}

export interface Evidence {
  id: number
  section: string | null
  page_number: number | null
  excerpt: string
  // Shown exactly as stored; the UI never upgrades UNVERIFIED.
  verification_status: string
}

export interface Claim {
  id: number
  paper_id: number
  claim_text: string
  claim_type: string | null
  confidence: number | null
  dataset: string | null
  methodology: string | null
  metric: string | null
  evidence: Evidence[]
}

export interface Brief {
  id: number
  mission_id: number
  run_id: number
  content: string
  created_at: string
}
