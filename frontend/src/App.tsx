import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from './api/client'
import { MissionPanel } from './components/MissionPanel'
import { RunList } from './components/RunList'
import { TopBar } from './components/TopBar'
import { Trace } from './components/Trace'

export default function App() {
  const [picked, setPicked] = useState<number | null>(null)
  // Default to the newest run until the user picks one.
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api.listRuns(20), refetchInterval: 1000 })
  const selected = picked ?? runs.data?.[0]?.id ?? null

  return (
    <div className="flex h-full flex-col">
      <TopBar />
      <main className="grid flex-1 grid-cols-[320px_1fr] gap-6 overflow-auto p-6">
        <MissionPanel onRunStarted={setPicked} />
        <div className="space-y-6">
          <RunList selected={selected} onSelect={setPicked} />
          {selected !== null ? <Trace runId={selected} /> : <p className="text-sm text-muted">Select or start a run to see its trace.</p>}
        </div>
      </main>
    </div>
  )
}
