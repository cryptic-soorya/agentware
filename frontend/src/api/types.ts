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
