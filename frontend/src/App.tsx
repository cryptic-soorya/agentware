import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from './api/client'
import { Brief } from './components/Brief'
import { Library } from './components/Library'
import { MissionPanel } from './components/MissionPanel'
import { PaperDetail } from './components/PaperDetail'
import { RunList } from './components/RunList'
import { TopBar } from './components/TopBar'
import { Trace } from './components/Trace'

export type View = 'run' | 'library'

export default function App() {
  const [view, setView] = useState<View>('run')
  const [paperId, setPaperId] = useState<number | null>(null)
  const [picked, setPicked] = useState<number | null>(null)
  // Default to the newest run until the user picks one.
  const runs = useQuery({ queryKey: ['runs'], queryFn: () => api.listRuns(20), refetchInterval: 1000 })
  const selected = picked ?? runs.data?.[0]?.id ?? null

  return (
    <div className="flex h-full flex-col">
      <TopBar view={view} onView={(v) => { setView(v); setPaperId(null) }} />
      <main className="flex-1 overflow-auto p-6 lg:px-10">
        {view === 'library' ? (
          paperId !== null ? (
            <PaperDetail id={paperId} onBack={() => setPaperId(null)} />
          ) : (
            <Library onOpen={setPaperId} />
          )
        ) : (
          <div className="mx-auto grid max-w-7xl grid-cols-1 gap-8 lg:grid-cols-[340px_1fr]">
            <MissionPanel onRunStarted={setPicked} />
            <div className="min-w-0 space-y-6">
              <RunList selected={selected} onSelect={setPicked} />
              {selected !== null ? <><Trace runId={selected} /><Brief runId={selected} /></> : <p className="bracket rounded-sm border border-dashed border-border p-10 text-center font-mono text-sm text-muted">Nothing to show yet. Create a mission on the left, then press “Run now” to watch the agent work.</p>}
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
