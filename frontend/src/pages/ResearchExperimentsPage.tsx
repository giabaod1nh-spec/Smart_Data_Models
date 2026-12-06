import { useEffect } from 'react'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { CONDITIONS, DEFINITIONS, LABELS, PURPOSES } from '@/utils/researchPresentation'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { useResearchComparison, useResearchDataset, useResearchRuns } from '@/api/researchApi'
import { at, samePublication, text, type Purpose } from '@/types/research'
import { DataNotice, PageHeader, Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { CohortEvidence, MetricSummary, MetricValue, PublicationNotice, PurposeBanner, RunEvidence, RunOptions } from '@/components/analytics/ResearchUI'
import '@/styles/research.css'

export function ResearchExperimentsPage() {
  const catalog = useResearchRuns()
  const current = useCurrentRun()
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  function set(values: Record<string, string>) { setParams(prev => { const next = new URLSearchParams(prev); Object.entries(values).forEach(([k, v]) => v ? next.set(k, v) : next.delete(k)); return next }) }
  const condition = params.get('condition') ?? ''
  const runs = (catalog.data ?? []).filter(r => r.publication.runId === params.get('run') || !condition || at(r.metadata, 'manifest', 'measurement', 'traffic_condition') === condition)
  const runId = params.get('run') ?? ''
  const defaultRunId = (runs.find(r => r.publication.status === 'PUBLISHED') ?? runs[0])?.publication.runId
  useEffect(() => {
    if (!params.get('run') && defaultRunId) setParams(prev => {
      if (prev.get('run')) return prev
      const next = new URLSearchParams(prev); next.set('run', defaultRunId); return next
    }, { replace: true })
  }, [defaultRunId, params, setParams])
  const run = runs.find(r => r.publication.runId === runId)
  const purpose: Purpose = PURPOSES.includes(params.get('purpose') as Purpose) ? params.get('purpose') as Purpose : 'OFFICIAL'
  const evaluation = useResearchDataset(runId, 'evaluation', { purpose })
  const network = useResearchDataset(runId, 'network', { purpose })
  const selectedWindow = params.get('window')
  const trip = evaluation.data?.items.find(r => `${r.startTime}:${r.endTime}` === selectedWindow) ?? evaluation.data?.items[0]
  const queue = network.data?.items.find(r => r.startTime === trip?.startTime && r.endTime === trip?.endTime)
  const fixedRuns = runs.filter(r => ['FIXED', 'FIXED_TIME'].includes(String(at(r.metadata, 'manifest', 'control_mode'))))
  const adaptiveRuns = runs.filter(r => at(r.metadata, 'manifest', 'control_mode') === 'ADAPTIVE')
  const fixed = params.get('fixed') ?? ''
  const defaultFixed = fixedRuns[0]?.publication.runId
  useEffect(() => {
    if (!params.get('fixed') && defaultFixed) setParams(prev => {
      if (prev.get('fixed')) return prev
      const next = new URLSearchParams(prev); next.set('fixed', defaultFixed); return next
    }, { replace: true })
  }, [defaultFixed, params, setParams])
  const adaptive = params.get('adaptive') ?? ''
  const comparison = useResearchComparison(fixed, adaptive)
  const comparisonCurrent = !comparison.data || (
    samePublication(comparison.data.fixed.publication, catalog.data?.find(r => r.publication.runId === fixed)?.publication)
    && samePublication(comparison.data.adaptive.publication, catalog.data?.find(r => r.publication.runId === adaptive)?.publication))
  const mismatch = (evaluation.data && network.data && !samePublication(evaluation.data.publication, network.data.publication)) ||
    (run && evaluation.data && !samePublication(run.publication, evaluation.data.publication))
  const officialUnavailable = purpose === 'OFFICIAL' && at(run?.metadata, 'official_evaluation_status') !== 'AVAILABLE'
  const failure = evaluation.error ?? network.error
  return <div className="ops-page research-page">
    <PageHeader title="Research experiments" description="Four thesis KPIs with completion evidence. Evaluate published outcomes before comparing control strategies." meta={<PurposeBanner purpose={purpose} />} actions={<button className="research-button" onClick={() => { void client.invalidateQueries({ queryKey: ['research'] }); void client.invalidateQueries({ queryKey: ['research-runs'] }); void client.invalidateQueries({ queryKey: ['research-comparison'] }) }}><RefreshCw size={15} />Refresh evidence</button>} />
    <p className="research-context">Active simulation: {current.data?.simulationRunId ?? 'none resolved'} · {current.data?.status ?? 'unavailable'} · Selected historical run: {runId || 'none'}. New runs do not replace this selection.</p>
    <button className="research-button" disabled={!current.data?.simulationRunId} onClick={() => set({ run: current.data?.simulationRunId ?? '', purpose: 'OPERATIONAL_60', condition: '', window: '' })}>Use active run · operational analysis</button>
    <Panel><div className="research-filters"><label>Traffic condition<select value={condition} onChange={e => set({ condition: e.target.value, run: '', fixed: '', adaptive: '', window: '' })}><option value="">All conditions</option>{CONDITIONS.map(c => <option key={c}>{c}</option>)}</select></label>
      <label className="research-run-filter">Evaluation run<select value={runId} onChange={e => set({ run: e.target.value, window: '' })}>{!runs.length && <option value="">No available runs</option>}<RunOptions runs={runs} /></select></label>
      <label>Evaluation purpose<select value={purpose} onChange={e => set({ purpose: e.target.value, window: '' })}>{PURPOSES.map(p => <option key={p}>{p}</option>)}</select></label>
      <label>Evaluation interval<select value={trip ? `${trip.startTime}:${trip.endTime}` : ''} onChange={e => set({ window: e.target.value })}>{!trip && <option value="">No interval</option>}{evaluation.data?.items.map(r => <option key={r.startTime} value={`${r.startTime}:${r.endTime}`}>[{r.startTime}, {r.endTime}) s</option>)}</select></label>
    </div></Panel>
    {catalog.isLoading ? <DataNotice state="loading" title="Loading available research runs" description="Reading run publication progress and historical evidence." /> : catalog.isError ? <DataNotice state="error" title="Research catalog unavailable" description="Check the Spring analytics profile and ClickHouse connection. No fabricated experiment values are displayed." /> : !runs.length ? <DataNotice state="empty" title="No analytical run for this condition" description="Eligible completed runs progress automatically through Silver and Gold." /> : <>
      <PublicationNotice run={run} />
      {failure ? <DataNotice state="error" title="Research evaluation unavailable" description={failure instanceof Error ? failure.message : 'Refresh and retry.'} /> : mismatch ? <DataNotice state="warning" title="Publication changed during loading" description="Refresh the selected run. Mixed publication revisions are hidden." /> : evaluation.isLoading || network.isLoading ? <DataNotice state="loading" title="Loading research measurements" description="Reading the run cohort and the matching network queue interval." /> : run?.publication.status !== 'PUBLISHED' ? null : <>
        {officialUnavailable && <DataNotice state="warning" title="Official evaluation has not completed" description={`${trip ? Object.values(trip.metrics).flatMap(m => m.reasons).filter((v, i, a) => a.indexOf(v) === i).join(' · ') : text(run?.metadata.official_evaluation_status)}. Official values remain unavailable; diagnostics require an explicit selection.`} action={<button className="research-button" onClick={() => set({ purpose: 'DIAGNOSTIC', window: '' })}>Inspect diagnostic results</button>} />}
        {purpose === 'OFFICIAL' && !officialUnavailable && trip && !queue && <DataNotice state="error" title="Official queue output is missing" description="The published run has no matching official network queue window. Gold must materialize it; no other purpose is substituted." />}
        <MetricSummary rows={[trip, queue]} names={['average_waiting_time_sec', 'average_queue_spatial_length_m', 'average_travel_time_sec', 'throughput_veh_per_hour']} />
        <Panel><PanelHeader title="Completion and censoring evidence" description="Completed-trip means do not describe all requested vehicles" /><div className="research-completion"><MetricValue name="completion_ratio_pct" metric={trip?.metrics.completion_ratio_pct} /><CohortEvidence row={trip} /></div>
          <p className="research-empty">Read waiting and travel time alongside unfinished trips. Lower completed-trip means can result from difficult trips not reaching their destination before cutoff.</p>
        </Panel>
        <MetricSummary rows={[trip, queue]} names={['average_time_loss_sec', 'average_departure_delay_sec', 'valid_queue_coverage_pct']} />
        <details className="research-evidence"><summary>Metric definitions & scientific references</summary><dl>{Object.entries(DEFINITIONS).map(([key, definition]) => <div key={key}><dt>{LABELS[key]}</dt><dd>{definition}</dd></div>)}</dl></details>
      </>}
      <RunEvidence run={run} />
    </>}
    <Panel><PanelHeader title="Fixed-Time versus Adaptive" description="Only compatible OFFICIAL runs can be compared. No overall winner score is assigned." /><div className="research-filters">
      <label className="research-run-filter">Fixed-Time baseline<select value={fixed} onChange={e => set({ fixed: e.target.value })}><option value="">Select a baseline</option><RunOptions runs={fixedRuns} /></select></label>
      <label className="research-run-filter">Adaptive run<select value={adaptive} onChange={e => set({ adaptive: e.target.value })}><option value="">{adaptiveRuns.length ? 'Select an Adaptive run' : 'No Adaptive run is available'}</option><RunOptions runs={adaptiveRuns} /></select></label>
    </div>
      {!fixed || !adaptive ? <DataNotice state="empty" title="A compatible pair is not available" description="Select an actual Fixed-Time and Adaptive run with complete official evaluation, matching demand, network, routes, seeds, measurement and cutoff policies. A single diagnostic run cannot establish an improvement." /> : comparison.isLoading ? <DataNotice state="loading" title="Checking experimental compatibility" description="The backend checks required evidence before comparing published values." /> : comparison.isError ? <DataNotice state="error" title="Comparison query unavailable" description="Refresh both runs and verify analytical publication readiness." /> : !comparisonCurrent ? <DataNotice state="warning" title="Comparison publication changed" description="Waiting for backend validation of the current revisions. Previous comparison values are hidden." /> : comparison.data && !comparison.data.compatible ? <div className="research-comparison-blocked"><h3>Official comparison is unavailable</h3><ul>{comparison.data.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul></div> : comparison.data?.compatible && <>
        {comparison.data.warnings.map(w => <DataNotice key={w} state="warning" title="Interpretation requires care" description={w} />)}
        <div className="research-cohort">{[['Fixed-Time', comparison.data.fixedCohort], ['Adaptive', comparison.data.adaptiveCohort]].map(([label, counts]) => <div key={String(label)}><strong>{String(label)}</strong><span>Requested {text(at(counts, 'requested_vehicles'))} · completed {text(at(counts, 'completed_trips'))} · unfinished {text(at(counts, 'unfinished_trips'))}</span></div>)}</div>
        <div className="research-comparison-bars">{comparison.data.metrics.map(m => {
          const max = Math.max(typeof m.fixed.value === 'number' ? m.fixed.value : 0, typeof m.adaptive.value === 'number' ? m.adaptive.value : 0, 1)
          return <div key={m.metric}><h3>{LABELS[m.metric]}</h3><small>{m.unit}</small>
            {[['Fixed-Time', m.fixed, 'fixed'], ['Adaptive', m.adaptive, 'adaptive']].map(([label, metric, style]) => {
              const value = typeof metric === 'object' && metric !== null ? metric : m.fixed
              return <div className="research-comparison-line" key={String(label)}><span>{String(label)}</span><div><i className={String(style)} style={{ width: `${typeof value.value === 'number' ? value.value / max * 100 : 0}%` }} /></div><MetricValue compact name={m.metric} metric={value} /></div>
            })}<p>{m.improvementPct === null ? m.reason : `${m.improvementPct.toFixed(2)}% relative improvement`}</p>
          </div>
        })}</div>
      </>}
    </Panel>
    <Panel><PanelHeader title="Six-condition experiment readiness" description="Actual available strategy/condition combinations; no synthetic experiments" /><div className="research-condition-list">{CONDITIONS.map(c => {
      const matching = (catalog.data ?? []).filter(r => at(r.metadata, 'manifest', 'measurement', 'traffic_condition') === c)
      return <div key={c}><strong>{c}</strong><span>{matching.length ? matching.map(r => `${String(at(r.metadata, 'manifest', 'control_mode'))} · ${String(r.metadata.official_evaluation_status)}`).join(', ') : 'No materialized run'}</span></div>
    })}</div></Panel>
  </div>
}
