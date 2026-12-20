// Intersection monitoring uses coherent Orion observations. No vehicle-stream subscription.
import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Clock3, RefreshCw } from 'lucide-react'
import { useRealtimeIntersection } from '@/hooks/useRealtimeIntersection'
import { useIntersectionControlContext } from '@/hooks/useIntersectionControlContext'
import { useRealtimeEventFeed } from '@/hooks/useRealtimeEventFeed'
import { RealtimeEventFeed } from '@/components/feedback/RealtimeEventFeed'
import { DataNotice, StatusPill } from '@/components/operations/OperationalUI'
import { DetailValue } from '@/components/intersection/DetailPrimitives'
import { ApproachMonitoringTable } from '@/components/intersection/ApproachMonitoringTable'
import { IntersectionSignalPanel } from '@/components/intersection/IntersectionSignalPanel'
import { IntersectionConditionsPanel } from '@/components/intersection/IntersectionConditionsPanel'
import { IntersectionScenarioPanel } from '@/components/intersection/IntersectionScenarioPanel'
import { IntersectionTrends } from '@/components/intersection/IntersectionTrends'
import { arrivalFlowPcuPerHour, avgSpeed, formatScenarioLabel, formatSimSec } from '@/transforms/realtimeTransforms'
import { buildApproachRows, detailScope, finiteNumber, snapshotCaptureAge, spatialQueueTotal } from '@/utils/intersectionDetail'
import { intersectionName } from '@/utils/trafficPresentation'
import { setStoredSelectedIntersectionId } from '@/utils/navigation'
import { apiErrorMessage, classifyApiError } from '@/utils/apiErrors'
import '@/styles/intersection-detail.css'

type RealtimeQuery = ReturnType<typeof useRealtimeIntersection>

export function IntersectionDetailPage() {
  const { intersectionId } = useParams<{ intersectionId: string }>()
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const query = useRealtimeIntersection(intersectionId)
  const run = query.currentRun.data
  const scope = detailScope(run?.simulationRunId, run?.runGeneration, intersectionId ?? '')

  useEffect(() => { if (intersectionId) setStoredSelectedIntersectionId(intersectionId) }, [intersectionId])
  useEffect(() => {
    const metadata = query.data?.metadata
    if (!metadata || !intersectionId) return
    const next = new URLSearchParams(params)
    if (metadata.simulationRunId) next.set('simulationRunId', metadata.simulationRunId)
    if (metadata.scenarioId) next.set('scenarioId', metadata.scenarioId)
    next.set('intersectionId', intersectionId)
    if (next.toString() !== params.toString()) navigate({ pathname: location.pathname, search: next.toString() }, { replace: true })
  }, [query.data?.metadata, intersectionId, params, navigate, location.pathname])

  if (!intersectionId) return <DataNotice state="error" title="Intersection ID missing" description="Choose an intersection from the inventory." />
  return <IntersectionDashboard key={scope} scope={scope} intersectionId={intersectionId} query={query}
    onBack={() => navigate(params.get('from')==='operations' ? '/operations' : `/analytics${params.toString() ? `?${params.toString()}` : ''}`)} />
}

function IntersectionDashboard({ intersectionId, query, scope, onBack }: {
  intersectionId: string; query: RealtimeQuery; scope: string; onBack: () => void
}) {
  const { data, isLoading, isError, error, dataUpdatedAt, requestMetricsRefresh } = query
  const [params] = useSearchParams()
  const run = query.currentRun.data
  const intersection = data?.intersection
  const metadata = data?.metadata
  const sensors = data?.vehicleSensors ?? []
  const lights = data?.trafficLights ?? []
  const rows = buildApproachRows(intersection, sensors, lights)
  const running = run?.status === 'RUNNING'
  const controls = useIntersectionControlContext(run?.simulationRunId, run?.runGeneration, running)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer) }, [])
  const age = snapshotCaptureAge(metadata?.freshnessSeconds, metadata?.capturedAt, dataUpdatedAt, now)
  const delayed = Boolean(data) && (isError || (age !== null && age > 5))
  const terminal = ['COMPLETE', 'STOPPED', 'INCOMPLETE'].includes(run?.status ?? '')
  const node = intersectionId.replace('urn:ngsi-ld:Intersection:', '')
  const participant = controls.data?.scenarios.intersections.includes(node) === true
  const controlsReady = Boolean(running && !controls.isError && controls.data && participant)
  const controlMessage = !running ? 'Controls are unavailable while the selected run is not running.'
    : controls.isLoading ? 'Resolving current engine capabilities…'
    : controls.isError ? apiErrorMessage(controls.error, 'Control engine unavailable; monitoring continues.')
    : !participant ? 'This intersection is not advertised as a control target.' : 'Control engine is aligned with the selected run.'
  const { events, addCommandEvent, clearFeed } = useRealtimeEventFeed(data)
  const phaseValues = [...new Set(lights.flatMap(light => light.currentPhase ? [light.currentPhase] : []))]
  const phase = intersection?.currentPhase ?? (phaseValues.length === 1 ? phaseValues[0] : null)
  const count = intersection?.totalVehicleCount
  const completeArrival = rows.length > 0 && rows.every(row => finiteNumber(row.sensor?.arrivalRatePcuPerSec))
  const arrival = completeArrival ? arrivalFlowPcuPerHour(sensors) : null
  const speed = avgSpeed(sensors)
  const queue = spatialQueueTotal(rows)
  const completeSensors = rows.length > 0 && rows.every(row => row.sensor !== null)
  const status = terminal ? run!.status : !data ? isLoading ? 'Loading' : run ? 'Awaiting observation' : 'Idle' : delayed ? 'Awaiting update' : 'Current snapshot'

  function onAccepted() {
    requestMetricsRefresh()
    void controls.refetch()
    addCommandEvent('Control request accepted', 'Waiting for engine execution and the next monitoring observation.', 'blue')
  }

  return <div className="intersection-detail">
    <header className="id-header">
      <div className="id-breadcrumb"><button className="id-back" onClick={onBack} id="detail-back-btn"><ArrowLeft size={14} /> {params.get('from')==='operations'?'Về bản đồ':'Back to analytics'}</button><span>Intersection monitoring</span></div>
      <div className="id-title-row"><div><p className="id-eyebrow">Giao lộ {node}</p><h1>{intersectionName(intersectionId, intersection?.name)}</h1>
        <p className="id-description">Các chỉ số tổng quan áp dụng cho toàn giao lộ. Chọn hướng vào để xem từng đoạn đường.</p></div>
        <div className="id-header-actions"><StatusPill tone={terminal ? 'neutral' : data ? 'info' : 'neutral'}>{status}</StatusPill>
          <button className="id-button" onClick={() => void query.refetch()} disabled={query.isFetching} aria-label="Refresh intersection data"><RefreshCw size={13} className={query.isFetching ? 'animate-spin' : ''} /> Refresh</button></div>
      </div>
      <div className="id-context-bar"><span><Clock3 size={13} /> Simulation <strong>{formatSimSec(metadata?.simulationTime)}</strong></span>
        <span>Observed condition <strong>{metadata?.scenarioId ? formatScenarioLabel(metadata.scenarioId) : 'Unavailable'}</strong></span>
        <span>Capture age <strong>{age === null ? 'Unavailable' : `${age.toFixed(1)} s`}</strong></span>
        <span>Lifecycle <strong>{run?.status ?? 'No selected run'}</strong></span>
        {data && <span className="id-update-note">{delayed && !terminal ? 'Keeping the last observation · waiting for the next update' : 'Coherent intersection observation'}</span>}
      </div>
      <details className="id-run-details"><summary>Run & source details</summary><dl><div><dt>Selected run</dt><dd>{run?.simulationRunId ?? 'None'}</dd></div><div><dt>Generation</dt><dd>{run?.runGeneration ?? 'Unavailable'}</dd></div>
        <div><dt>Observation</dt><dd>{metadata?.observationId ?? 'Awaiting observation'}</dd></div><div><dt>Captured at</dt><dd>{metadata?.capturedAt ?? 'Unavailable'}</dd></div><div><dt>Source</dt><dd>SUMO → Observation V1 → Projector → Orion → Spring</dd></div></dl></details>
    </header>

    {!data && !isLoading && <DataNotice state={isError && classifyApiError(error) !== 'unavailable' ? 'error' : 'empty'}
      title={!run ? 'No active simulation selected' : 'Waiting for the first coherent observation'}
      description={isError ? apiErrorMessage(error, 'Measurements will appear when the next observation is available.') : 'There is no snapshot to display yet. Automatic refresh continues.'} />}
    {data && !completeSensors && <p className="id-partial-note" role="status">Partial sensor coverage. Unavailable measurements are marked —.</p>}

    <section className="id-kpis" aria-label="Intersection traffic overview">
      {[
        { id: 'vehicles', label: 'Vehicles on approaches', value: count, unit: 'veh', decimals: 0, note: 'Current vehicles on monitored incoming approaches' },
        { id: 'arrival-flow', label: 'Arrival flow', value: arrival, unit: 'PCU/h', decimals: 0, note: 'Σ reported approach arrival rates × 3,600' },
        { id: 'speed', label: 'Average speed', value: speed, unit: 'km/h', decimals: 2, note: 'Unweighted mean of available sensor speeds' },
        { id: 'queue', label: 'Spatial queue length', value: queue, unit: 'm', decimals: 1, note: 'Sum of reported directional queue lengths' },
      ].map(metric => <div className="id-kpi" key={metric.id} id={`kpi-detail-${metric.id}`} role="region" aria-label={metric.label}>
        <span className="id-kpi-label">{metric.label}</span><div className="id-kpi-value">{isLoading ? <span className="id-loading-value">Loading…</span> : <DetailValue value={metric.value} unit={metric.unit} decimals={metric.decimals} />}</div>
        <p>{metric.note}</p></div>)}
    </section>

    <ApproachMonitoringTable node={node} rows={rows} loading={isLoading} time={metadata?.simulationTime} />
    <div className="id-monitoring-grid"><IntersectionSignalPanel intersectionId={intersectionId} lights={lights} phase={phase}
      mode={!controls.isError && controls.data ? controls.data.health.control_mode : null} controlsReady={controlsReady} controlMessage={controlMessage} onAccepted={onAccepted}
      snapshotUpdatedAt={dataUpdatedAt} controlUpdatedAt={controls.dataUpdatedAt} />
      <IntersectionConditionsPanel intersection={intersection} /></div>
    <IntersectionTrends data={data} scope={scope} rows={rows} />
    <IntersectionScenarioPanel intersectionId={intersectionId} currentScenario={metadata?.scenarioId ?? null}
      networkDemand={!controls.isError && controls.data ? controls.data.health.demand_profile_id : null} catalog={controls.isError ? undefined : controls.data?.scenarios}
      controlsReady={controlsReady} controlMessage={controlMessage} onAccepted={onAccepted} snapshotUpdatedAt={dataUpdatedAt} />
    <details className="id-panel id-session-events"><summary>Session event log <span className="id-caption">{events.length} events · this run only</span></summary>
      <div className="id-event-content"><RealtimeEventFeed events={events} onClear={clearFeed} /></div></details>
    <footer className="id-page-note">Live monitoring snapshots are separate from published TCCS and historical research results.</footer>
  </div>
}
