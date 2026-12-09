import { useEffect } from 'react'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { CONDITIONS, PURPOSES } from '@/utils/researchPresentation'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { useResearchDataset, useResearchRuns } from '@/api/researchApi'
import { at, object, samePublication, text, type Purpose, type ResearchRun } from '@/types/research'
import { DataNotice, PageHeader, Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { MetricSummary, PublicationNotice, PurposeBanner, ResearchTable, RunEvidence, RunOptions } from '@/components/analytics/ResearchUI'
import { DirectionChart, ResearchTrend, SignalService, VehicleComposition } from '@/components/analytics/ResearchCharts'
import '@/styles/research.css'

const windowId = (r: { startTime: number; endTime: number }) => `${r.startTime}:${r.endTime}`
export function ResearchAnalyticsPage() {
  const catalog = useResearchRuns()
  const current = useCurrentRun()
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  function set(values: Record<string, string>) { setParams(prev => { const next = new URLSearchParams(prev); Object.entries(values).forEach(([k, v]) => v ? next.set(k, v) : next.delete(k)); return next }) }
  const condition = params.get('condition') ?? ''
  const strategy = params.get('strategy') ?? ''
  const runs = (catalog.data ?? []).filter(r => r.publication.runId === params.get('run') || (!condition || at(r.metadata, 'manifest', 'measurement', 'traffic_condition') === condition) && (!strategy || at(r.metadata, 'manifest', 'control_mode') === strategy))
  const runId = params.get('run') ?? ''
  const defaultRunId = (runs.find(r => r.publication.runId === current.data?.simulationRunId) ?? runs.find(r => r.publication.status === 'PUBLISHED') ?? runs[0])?.publication.runId
  useEffect(() => {
    if (!params.get('run') && defaultRunId) setParams(prev => {
      if (prev.get('run')) return prev
      const next = new URLSearchParams(prev); next.set('run', defaultRunId); return next
    }, { replace: true })
  }, [defaultRunId, params, setParams])
  const selected = runs.find(r => r.publication.runId === runId)
  const purpose: Purpose = PURPOSES.includes(params.get('purpose') as Purpose) ? params.get('purpose') as Purpose : 'OPERATIONAL_60'
  const filters = { purpose, startTime: params.get('start') ? Number(params.get('start')) : undefined, endTime: params.get('end') ? Number(params.get('end')) : undefined }
  const network = useResearchDataset(runId, 'network', filters)
  const evaluation = useResearchDataset(runId, 'evaluation', filters)
  const chosen = network.data?.items.find(r => windowId(r) === params.get('window')) ?? network.data?.items.at(-1)
  const detailFilters = { purpose, startTime: chosen?.startTime, endTime: chosen?.endTime }
  const intersections = useResearchDataset(runId, 'intersections', detailFilters, Boolean(chosen))
  const intersection = params.get('intersection') ?? ''
  const direction = params.get('direction') ?? ''
  const directions = useResearchDataset(runId, 'directions', { ...detailFilters, intersectionId: intersection }, Boolean(chosen && intersection))
  const lanes = useResearchDataset(runId, 'lanes', { ...detailFilters, intersectionId: intersection || undefined, directionId: direction || undefined }, Boolean(chosen))
  const movements = useResearchDataset(runId, 'movements', { ...detailFilters, intersectionId: intersection || undefined, directionId: direction || undefined }, Boolean(chosen))
  const queries = [network, evaluation, intersections, directions, lanes, movements]
  const hasError = queries.find(q => q.isError)
  const mismatch = queries.some(q => q.data && selected && !samePublication(q.data.publication, selected.publication))
  const activeRun: ResearchRun | undefined = selected
  const rows = (queries.flatMap(q => q.data?.items ?? []))
  const missingOfficial = purpose === 'OFFICIAL' && !chosen
  const engineeringRows = [...(lanes.data?.items ?? []), ...(movements.data?.items ?? [])]
  const stopLanes = (lanes.data?.items ?? []).filter(r => Object.keys(object(at(r.details, 'engineering', 'lane_parameters'))).length)
  const qualifiedLanes = stopLanes.filter(r => r.metrics.saturation_flow_pcu_h?.value !== null && r.metrics.saturation_flow_pcu_h?.value !== undefined)
  const qualifiedMovements = movements.data?.items.filter(r => typeof r.metrics.saturation_flow_pcu_h?.value === 'number') ?? []
  const validCapacity = stopLanes.filter(r => typeof r.metrics.capacity_pcu_h?.value === 'number')
  const validLos = stopLanes.filter(r => r.metrics.los?.value !== null && r.metrics.los?.value !== undefined)
  const strategies = [...new Set((catalog.data ?? []).map(r => at(r.metadata, 'manifest', 'control_mode')).filter(v => typeof v === 'string'))] as string[]
  return <div className="ops-page research-page">
    <PageHeader title="Traffic analytics" description="Progressive and finalized Gold measurements with TCCS engineering evidence. Select a run to inspect its published windows." meta={<PurposeBanner purpose={purpose} />} actions={<button className="research-button" onClick={() => { void client.invalidateQueries({ queryKey: ['research'] }); void client.invalidateQueries({ queryKey: ['research-runs'] }) }}><RefreshCw size={15} />Refresh results</button>} />
    <p className="research-context">Active simulation: {current.data?.simulationRunId ?? 'none resolved'} · {current.data?.status ?? 'unavailable'} · Selected historical run: {runId || 'none'}. New runs do not replace this selection.</p>
    <button className="research-button" disabled={!current.data?.simulationRunId} onClick={() => set({ run: current.data?.simulationRunId ?? '', purpose: 'OPERATIONAL_60', condition: '', strategy: '', start: '', end: '', window: '', intersection: '', direction: '' })}>Use active run · operational analysis</button>
    <Panel><div className="research-filters">
      <label>Traffic condition<select value={condition} onChange={e => set({ condition: e.target.value, run: '', intersection: '', direction: '', window: '' })}><option value="">All conditions</option>{CONDITIONS.map(c => <option key={c}>{c}</option>)}</select></label>
      <label>Control strategy<select value={strategy} onChange={e => set({ strategy: e.target.value, run: '', intersection: '', direction: '', window: '' })}><option value="">All strategies</option>{strategies.map(s => <option key={s}>{s}</option>)}</select></label>
      <label className="research-run-filter">Simulation run<select value={runId} onChange={e => set({ run: e.target.value, intersection: '', direction: '', window: '' })}>{!runs.length && <option value="">No available runs</option>}<RunOptions runs={runs} /></select></label>
      <label>Analysis purpose<select value={purpose} onChange={e => set({ purpose: e.target.value, window: '' })}>{PURPOSES.map(p => <option key={p}>{p}</option>)}</select></label>
      <label>Published window<select value={chosen ? windowId(chosen) : ''} onChange={e => set({ window: e.target.value })}>{!chosen && <option value="">No available interval</option>}{network.data?.items.map(r => <option key={windowId(r)} value={windowId(r)}>[{r.startTime}, {r.endTime}) s · {r.endTime - r.startTime}s</option>)}</select></label>
      <label>From (simulation s)<input type="number" min="0" value={params.get('start') ?? ''} placeholder="All" onChange={e => set({ start: e.target.value, window: '' })} /></label>
      <label>Until (simulation s)<input type="number" min="0" value={params.get('end') ?? ''} placeholder="All" onChange={e => set({ end: e.target.value, window: '' })} /></label>
    </div></Panel>
    {catalog.isLoading ? <DataNotice state="loading" title="Loading analytical run catalog" description="Reading published Gold metadata through Spring Boot." /> : catalog.isError ? <DataNotice state="error" title="Run catalog unavailable" description="Check the Spring analytics profile and ClickHouse connection, then refresh. No mock results are substituted." /> : !runs.length ? <DataNotice state="empty" title="No analytical runs match these filters" description="Gold publishes closed measurement windows after warm-up, then finalizes available results at the actual stop time. The catalog refreshes every 15 seconds." /> : <>
      <PublicationNotice run={activeRun} />
      {hasError ? <DataNotice state="error" title="Analytical query unavailable" description={hasError.error instanceof Error ? hasError.error.message : 'Check the selected range and refresh.'} /> : mismatch ? <DataNotice state="warning" title="Publication changed" description="Refresh results to read one consistent published revision. Mixed revisions are hidden." /> : network.isLoading ? <DataNotice state="loading" title="Reading Gold measurements" description="Preserving nulls, quality and original window boundaries." /> : activeRun?.publication.status !== 'PUBLISHED' ? null : missingOfficial ? <DataNotice state="warning" title="Official evaluation is unavailable" description={`${evaluation.data?.items.flatMap(r => Object.values(r.metrics).flatMap(m => m.reasons)).filter((v, i, a) => a.indexOf(v) === i).join(' · ') || 'No eligible official interval is published.'} Actual cutoff ${text(selected?.metadata.actual_cutoff)} s; warm-up ${text(at(selected?.metadata, 'manifest', 'measurement', 'warmup_duration'))} s. No diagnostic or operational values are substituted.`} action={<button className="research-button" onClick={() => set({ purpose: 'DIAGNOSTIC', window: '' })}>View diagnostic explicitly</button>} /> : !chosen ? <DataNotice state="empty" title="No matching published windows" description="Choose another range or purpose; no windows are recalculated here." /> : <>
        <MetricSummary rows={[chosen]} names={['average_queue_spatial_length_m', 'average_speed_kmh', 'approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h']} />
        <div className="research-context"><span>Interval [{chosen.startTime}, {chosen.endTime}) s</span><span>Coverage {text(chosen.metrics.valid_queue_coverage_pct?.value)}%</span><span>{intersections.data?.items.length ?? '…'} monitored intersections</span><span>Pooled monitored lane-time queue; monitored-area speed</span></div>
        {rows.some(r => Object.values(r.metrics).some(m => m.status === 'PARTIAL')) && <DataNotice state="warning" title="Partial measurements in this interval" description="Coverage gaps, censored queues or unresolved crossings remain visible. Inspect a value for its original quality reasons." />}
        {!purpose.startsWith('OPERATIONAL') ? <p className="research-empty">Select OPERATIONAL_60 or OPERATIONAL_300 for published temporal trends.</p> : <div className="research-chart-grid">
          <ResearchTrend rows={network.data?.items ?? []} names={['average_queue_spatial_length_m']} title="Queue evolution" unit="m/monitored lane" />
          <ResearchTrend rows={network.data?.items ?? []} names={['average_speed_kmh']} title="Monitored speed evolution" unit="km/h" />
          <ResearchTrend rows={network.data?.items ?? []} names={['approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h']} title="Arrival versus served flow" unit="veh/h" />
          <ResearchTrend rows={network.data?.items ?? []} names={['approach_arrival_flow_pcu_h', 'stop_line_served_flow_pcu_h']} title="Mixed-traffic boundary flow" unit="PCU/h" />
          <ResearchTrend rows={network.data?.items ?? []} names={['stopped_vehicle_ratio_pct']} title="Stopped vehicle samples" unit="%" />
        </div>}
        <ResearchTable title="Intersection comparison" rows={intersections.data?.items ?? []} names={['average_queue_spatial_length_m', 'average_queued_vehicle_count', 'average_speed_kmh', 'approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h', 'approach_arrival_flow_pcu_h', 'observed_residual_queue_veh']} onSelect={r => set({ intersection: r.scopeId, direction: '' })} />
        <div className="research-filters research-detail-filters"><label>Intersection<select aria-label="Detail intersection" value={intersection} onChange={e => set({ intersection: e.target.value, direction: '' })}><option value="">All monitored intersections</option>{intersections.data?.items.map(r => <option key={r.scopeId}>{r.scopeId}</option>)}</select></label><label>Direction<select value={direction} disabled={!intersection} onChange={e => set({ direction: e.target.value })}><option value="">All approaches</option>{directions.data?.items.map(r => <option key={r.scopeId} value={r.scopeId.split('/')[1]}>{r.scopeId.split('/')[1]}</option>)}</select></label></div>
        {intersection && <><div className="research-chart-grid"><DirectionChart rows={directions.data?.items ?? []} names={['approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h']} title={`${intersection} · directional flow`} unit="veh/h" /><DirectionChart rows={directions.data?.items ?? []} names={['average_queue_spatial_length_m']} title={`${intersection} · observed queue by approach`} unit="m/monitored lane" /></div>
          <VehicleComposition rows={directions.data?.items ?? []} />
          <ResearchTable title={`${intersection} · direction detail`} rows={directions.data?.items ?? []} names={['average_queue_spatial_length_m', 'average_speed_kmh', 'approach_arrival_flow_pcu_h', 'stop_line_served_flow_pcu_h', 'observed_residual_queue_veh']} onSelect={r => set({ direction: r.scopeId.split('/')[1] })} />
        </>}
        <Panel><PanelHeader title="Actual signal service" description="Observed measurements, separate from effective green and capacity" /><SignalService row={intersection ? directions.data?.items.find(r => r.scopeId.endsWith(`/${direction}`)) ?? intersections.data?.items.find(r => r.scopeId === intersection) : chosen} /></Panel>
        <MetricSummary rows={[chosen]} names={['approach_arrival_flow_pcu_h', 'stop_line_served_flow_pcu_h', 'intersection_departure_flow_pcu_h']} />
        <Panel><PanelHeader title="TCCS engineering applicability" description="Qualified geometry references do not establish intersection capacity or field calibration" /><div className="research-coverage">
          <div><strong>{qualifiedMovements.length}/{movements.data?.items.length ?? 0}</strong><span>Movement saturation references</span></div><div><strong>{qualifiedLanes.length}/{stopLanes.length}</strong><span>Physical-lane saturation values</span></div><div><strong>{validCapacity.length}/{stopLanes.length}</strong><span>Physical-lane capacity coverage</span></div><div><strong>{validLos.length}/{stopLanes.length}</strong><span>Physical-lane LOS coverage</span></div>
        </div><p className="research-empty">{engineeringRows.length ? 'Shared-lane proportions, turning geometry, complete cycles and model prerequisites determine availability. Inspect each row below.' : 'No engineering scopes are available for this interval.'}</p></Panel>
        <ResearchTable title="Lane measurements & physical-lane assessment" rows={lanes.data?.items ?? []} names={['average_queue_spatial_length_m', 'average_speed_kmh', 'saturation_flow_pcu_h', 'capacity_pcu_h', 'los']} detail />
        <ResearchTable title="Movement service & saturation references" rows={movements.data?.items ?? []} names={['stop_line_served_flow_pcu_h', 'saturation_headway_sec', 'saturation_flow_pcu_h', 'capacity_pcu_h', 'degree_of_saturation', 'model_delay_sec', 'los']} detail />
      </>}
      <RunEvidence run={activeRun} />
    </>}
  </div>
}
