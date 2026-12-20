import {useOperationsLos} from '@/hooks/useOperationsLos'
import {TrafficMap} from '@/components/operations/TrafficMap'
import { useNavigate } from 'react-router-dom'
import { Car, Clock3, Gauge } from 'lucide-react'
import { useIntersectionList } from '@/hooks/useIntersectionList'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { useLiveVehicleStream } from '@/hooks/useLiveVehicleStream'
import { useRlAgentStatus } from '@/hooks/useRlAgentStatus'
import { PublishedHistory } from '@/components/analytics/PublishedHistory'
import { getIntersectionDisplayName } from '@/utils/intersectionDisplayName'
import { DataNotice, MetricStrip, PageHeader, Panel, PanelHeader, StatusPill } from '@/components/operations/OperationalUI'
import { apiErrorMessage } from '@/utils/apiErrors'

function formatLifecycleLabel(
  run: { status?: string | null; runtimeLiveness?: string | null; terminationReason?: string | null } | null | undefined,
  liveStatus: string,
): string {
  if (!run?.status) return 'unavailable'
  if (run.status === 'RUNNING') {
    if (run.runtimeLiveness === 'UNCERTAIN') return 'RUNNING · liveness uncertain'
    if (liveStatus !== 'connected') return 'RUNNING · paused / stream idle'
    return 'RUNNING'
  }
  if (run.status === 'STOPPED') return 'STOPPED · intentional shutdown'
  if (run.status === 'INCOMPLETE') {
    return run.terminationReason
      ? `INCOMPLETE · unexpected termination (${run.terminationReason})`
      : 'INCOMPLETE · unexpected termination'
  }
  if (run.status === 'COMPLETE') return 'COMPLETE · finished'
  return run.status
}

export function OperationsPage() {
  const navigate = useNavigate()
  const current = useCurrentRun()
  const los = useOperationsLos(current.data?.simulationRunId ?? undefined)
  const inventory = useIntersectionList()
  const live = useLiveVehicleStream(true)
  const rl = useRlAgentStatus(true)
  const stats = live.status === 'connected' ? live.stats : null
  const progress = current.data?.intersections ?? {}
  const ready = Object.values(progress).filter(p => p.projectionStatus === 'APPLIED').length
  // Asynchronous intersection snapshots are ranked individually, never summed.
  const ranked = [...(inventory.intersections ?? [])].sort((a, b) =>
    (b.totalVehicleCount ?? -1) - (a.totalVehicleCount ?? -1))
  return <div className="ops-page ops-overview">
    <PageHeader title="Traffic operations" description="Current traffic measurements and separately selected published history. Realtime does not wait for research warm-up." meta={<><StatusPill tone={live.status === 'connected' ? 'healthy' : 'warning'}>TraCI {live.status}</StatusPill><span>Active run: {current.data?.simulationRunId ?? 'none resolved'}</span></>} />
    <div className="simulation-context"><span>Lifecycle: {formatLifecycleLabel(current.data, live.status)}</span><span>Projection: {current.data?.projectionStatus ?? 'unavailable'}</span><span>Applied coverage: {current.data ? `${ready}/${Object.keys(progress).length} intersections` : 'unknown'}</span><span>Stream clock: {live.simulationTime ?? '—'} s</span></div>
    <MetricStrip metrics={[
      { label: 'Active vehicles', value: stats ? stats.vehicleCount.toLocaleString() : '—', unit: 'veh', icon: <Car size={17} />, meta: 'Readable active vehicles · TraCI frame', unavailable: !stats },
      { label: 'Average speed', value: stats ? stats.averageSpeed.toFixed(2) : '—', unit: 'km/h', icon: <Gauge size={17} />, meta: 'Mean over readable vehicles · TraCI frame', unavailable: !stats },
      { label: 'Stopped vehicles', value: stats ? stats.waitingVehicles.toLocaleString() : '—', unit: 'veh', icon: <Clock3 size={17} />, meta: 'Readable vehicles · speed < 0.1 m/s', unavailable: !stats },
    ]} />
    <TrafficMap report={los} live={live} runId={current.data?.simulationRunId} generation={current.data?.runGeneration} />
    <Panel><PanelHeader title="Current intersections · ranked by reported vehicle count (veh)" description="Independent observation cycles; no synchronized network total. Select an intersection for current signal and sensor state." />
      {current.isError ? <DataNotice state="error" title="Current-run context unavailable" description={apiErrorMessage(current.error, 'Projector or backend unavailable')} /> : current.isLoading ? <DataNotice state="loading" title="Resolving active run" description="Reading Projector V1 selection." /> : !current.data ? <DataNotice state="empty" title="No active simulation registered" description="Historical Gold results remain available below." /> : inventory.isError ? <DataNotice state="error" title="Orion intersection inventory unavailable" description={inventory.statusMessage} /> : <>
        {Object.entries(progress).filter(([, p]) => p.projectionStatus !== 'APPLIED').map(([id, p]) => <p key={id}>{id}: {p.projectionStatus}</p>)}
        <div className="ranking-list">{ranked.map((item, i) => <button className="ranking-row" key={item.id} onClick={() => item.id && navigate(`/intersections/${encodeURIComponent(item.id)}`)}>
          <span className="ranking-index">{i + 1}</span><span className="ranking-main"><strong>{getIntersectionDisplayName(item.id ?? '', item.name)}</strong><small>{item.totalVehicleCount ?? 'unavailable'} veh · simulation {item.simulationTime ?? '—'} s · {item.currentPhase ?? 'phase unavailable'}</small></span><span>{item.overallTrafficStatus ?? item.derivedTrafficState ?? item.projectionStatus ?? 'state unavailable'}</span>
        </button>)}</div>
        {!ranked.length && <DataNotice state="empty" title="Waiting for current-run observations" description="No current-run entity is available yet; polling continues automatically." />}
      </>}
    </Panel>
    <Panel><PanelHeader title="Controller telemetry" description="Controller outputs are separate from traffic performance measurements." actions={<button className="text-button" onClick={() => navigate('/adaptive-control')}>Inspect controller</button>} />
      {rl.isError ? <DataNotice state="warning" title="Controller status unavailable" description="Traffic measurements and Gold history remain independent." /> : !rl.enabled ? <p>Adaptive control is not active.</p> : <div className="agent-table">{rl.agents.map(a => <div className="agent-row" key={a.id}><strong>{a.id}</strong><span>Action {a.action ?? '—'}</span><span>Phase {a.phase ?? '—'}</span><span>Reward {a.reward ?? '—'}</span></div>)}</div>}
    </Panel>
    <PublishedHistory />
  </div>
}
