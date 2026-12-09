import { useEffect, useState } from 'react'
import { useResearchDataset, useResearchRuns } from '@/api/researchApi'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { samePublication, type Purpose } from '@/types/research'
import { DataNotice, Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { PublicationNotice, ResearchTable, RunOptions } from './ResearchUI'
import { ResearchTrend } from './ResearchCharts'
import '@/styles/research.css'

/** Historical selection stays pinned when the active simulation or catalog changes. */
export function PublishedHistory() {
  const catalog = useResearchRuns()
  const current = useCurrentRun()
  const [runId, setRunId] = useState('')
  const [purpose, setPurpose] = useState<Purpose>('OPERATIONAL_60')
  const [interval, setInterval] = useState('')
  useEffect(() => {
    if (!runId && catalog.data?.length) {
      setRunId((catalog.data.find(r => r.publication.status === 'PUBLISHED') ?? catalog.data[0]).publication.runId)
    }
  }, [catalog.data, runId])
  const selected = catalog.data?.find(r => r.publication.runId === runId)
  const published = selected?.publication.status === 'PUBLISHED'
  const network = useResearchDataset(runId, 'network', { purpose }, published)
  const windows = network.data?.items ?? []
  const windowKey = (r: { startTime: number; endTime: number }) => `${r.startTime}:${r.endTime}`
  const chosen = windows.find(r => windowKey(r) === interval) ?? windows.at(-1)
  const filters = { purpose, startTime: chosen?.startTime, endTime: chosen?.endTime }
  const intersections = useResearchDataset(runId, 'intersections', filters, Boolean(published && chosen))
  const movements = useResearchDataset(runId, 'movements', filters, Boolean(published && chosen))
  const matches = (p: typeof network.data) => !p || samePublication(p.publication, selected?.publication)
  const exact = (r: { startTime: number; endTime: number }) => r.startTime === chosen?.startTime && r.endTime === chosen?.endTime
  const ranking = (intersections.data?.items ?? []).filter(exact).sort((a, b) =>
    (typeof b.metrics.average_queue_spatial_length_m?.value === 'number' ? b.metrics.average_queue_spatial_length_m.value : -1)
    - (typeof a.metrics.average_queue_spatial_length_m?.value === 'number' ? a.metrics.average_queue_spatial_length_m.value : -1))
  return <section className="research-page" aria-label="Published historical performance">
    <Panel><PanelHeader title="Published historical performance" description="Historical selection is independent of the active simulation. Default: latest published catalog run; selection stays pinned." />
      <div className="research-filters">
        <button className="research-button" disabled={!current.data?.simulationRunId} onClick={() => { setRunId(current.data?.simulationRunId ?? ''); setPurpose('OPERATIONAL_60'); setInterval('') }}>Use active run</button>
        <label>Historical run<select value={runId} onChange={e => { setRunId(e.target.value); setInterval('') }}><option value="" disabled>Select a run</option><RunOptions runs={catalog.data ?? []} /></select></label>
        <label>Purpose<select value={purpose} onChange={e => { setPurpose(e.target.value as Purpose); setInterval('') }}>{(['OFFICIAL', 'DIAGNOSTIC', 'OPERATIONAL_60', 'OPERATIONAL_300'] as const).map(p => <option key={p}>{p}</option>)}</select></label>
        <label>Published interval<select value={chosen ? windowKey(chosen) : ''} onChange={e => setInterval(e.target.value)}><option value="" disabled>No interval</option>{windows.map(r => <option key={windowKey(r)} value={windowKey(r)}>[{r.startTime}, {r.endTime}) s</option>)}</select></label>
      </div>
      {catalog.isError ? <DataNotice state="error" title="Gold catalog unavailable" description="Realtime monitoring continues independently. Check the analytics API connection." /> : catalog.isLoading ? <DataNotice state="loading" title="Loading Gold catalog" description="Reading publication metadata." /> : !selected ? <DataNotice state="empty" title="No analytical run selected" description="Completed eligible runs are published automatically by Gold." /> : <PublicationNotice run={selected} />}
    </Panel>
    {published && (network.isError ? <DataNotice state="error" title="Network history unavailable" description={network.error.message} /> : !matches(network.data) ? <DataNotice state="warning" title="Publication changed" description="Waiting for the selected revision to refresh." /> : network.isLoading ? <DataNotice state="loading" title="Loading published windows" description="Preserving original weighting and measurement scope." /> : !chosen ? <DataNotice state="empty" title="No published interval for this purpose" description="Select another purpose explicitly; no result is substituted." /> : <>
      <p>Historical run {runId} · {purpose} · [{chosen.startTime}, {chosen.endTime}) s · {chosen.populationScope}</p>
      <div className="research-chart-grid">
        <ResearchTrend rows={windows} names={['average_speed_kmh']} title="Monitored network speed" unit="km/h" />
        <ResearchTrend rows={windows} names={['average_queue_spatial_length_m']} title="Monitored network queue" unit="m/monitored lane" />
      </div>
      {intersections.isError ? <DataNotice state="error" title="Historical ranking unavailable" description={intersections.error.message} /> : !matches(intersections.data) ? <DataNotice state="warning" title="Ranking revision changed" description="Waiting for the same publication as the network chart." /> : intersections.isLoading ? <DataNotice state="loading" title="Loading historical ranking" description="Reading the selected published interval." /> : <ResearchTable title="Historical ranking by average spatial queue (m/monitored lane)" rows={ranking} names={['average_queue_spatial_length_m', 'average_speed_kmh']} />}
      {movements.isError ? <DataNotice state="error" title="Signal service unavailable" description={movements.error.message} /> : !matches(movements.data) ? <DataNotice state="warning" title="Signal service revision changed" description="Waiting for the selected publication." /> : movements.isLoading ? <DataNotice state="loading" title="Loading signal service" description="Reading physical signal-link observations." /> : <ResearchTable title="Movement signal service · physical-link-seconds, separate protected/permissive categories" rows={(movements.data?.items ?? []).filter(exact)} names={['protected_green_sec', 'permissive_green_sec', 'red_sec', 'yellow_sec']} />}
    </>)}
  </section>
}
