import type { Brief, Claim, Mission, MissionIn, Paper, PaperDetail, Run, RunEvent, StopResult } from './types'

// Every failure is surfaced to the caller (CLAUDE.md rule 11: nothing fails
// silently). The backend sends {"detail": "..."} for HTTP errors.
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body: unknown = await res.json()
      if (typeof body === 'object' && body !== null && 'detail' in body) {
        detail = String((body as { detail: unknown }).detail)
      }
    } catch {
      // Body was not JSON; the status text is the best we have.
    }
    throw new ApiError(res.status, detail)
  }
  return (await res.json()) as T
}

export const api = {
  listMissions: () => request<Mission[]>('/missions'),
  createMission: (body: MissionIn) =>
    request<Mission>('/missions', { method: 'POST', body: JSON.stringify(body) }),
  listPapers: (limit = 100) => request<Paper[]>(`/papers?limit=${limit}`),
  getPaper: (id: number) => request<PaperDetail>(`/papers/${id}`),
  paperClaims: (id: number) => request<Claim[]>(`/papers/${id}/claims`),
  runBrief: (id: number) => request<Brief>(`/runs/${id}/brief`),
  listRuns: (limit = 50) => request<Run[]>(`/runs?limit=${limit}`),
  getRun: (id: number) => request<Run>(`/runs/${id}`),
  startRun: (missionId: number) =>
    request<Run>('/runs', { method: 'POST', body: JSON.stringify({ mission_id: missionId }) }),
  runEvents: (id: number) => request<RunEvent[]>(`/runs/${id}/events`),
  stopRun: (id: number) => request<StopResult>(`/runs/${id}/stop`, { method: 'POST' }),
}
