import { useId } from 'react'
import { at, object, text, type Purpose, type ResearchMetric, type ResearchRow, type ResearchRun } from '@/types/research'
import { DataNotice, Panel, PanelHeader, StatusPill } from '@/components/operations/OperationalUI'

import { DEFINITIONS, LABELS, formatValue, reason } from '@/utils/researchPresentation'

export function MetricValue({ metric, name, compact = false }: { metric?: ResearchMetric; name: string; compact?: boolean }) {
  const id = useId()
  return <span className={`research-value ${metric?.status === 'PARTIAL' ? 'is-partial' : ''}`}>
    <span aria-describedby={id} tabIndex={0}>{formatValue(metric)}{!compact && metric && <small> {metric.unit}</small>}</span>
    {metric?.status === 'PARTIAL' && <span className="research-partial-label">PARTIAL</span>}
    {(formatValue(metric) === 'N/A' || (!compact && metric?.status !== 'PARTIAL')) && <small>{metric?.status ?? 'UNAVAILABLE'}</small>}
    <span id={id} className="research-help" role="tooltip">{DEFINITIONS[name] ?? LABELS[name] ?? name}<br />
      {metric ? `${metric.population} · ${metric.unit}` : 'No measurement was materialized for this scope.'}
      {metric?.reasons.map(r => <span key={r}><br />{reason(r)}</span>)}
      {metric?.denominator !== null && metric?.denominator !== undefined && <span><br />Numerator: {text(metric.numerator)} · denominator: {text(metric.denominator)}</span>}
    </span>
  </span>
}
export function MetricSummary({ rows, names }: { rows: Array<ResearchRow | undefined>; names: string[] }) {
  return <div className="research-instruments">{names.map(name => {
    const metric = rows.find(r => r?.metrics[name])?.metrics[name]
    return <div key={name}><span>{LABELS[name] ?? name}</span><MetricValue name={name} metric={metric} /></div>
  })}</div>
}
export function RunOptions({ runs }: { runs: ResearchRun[] }) {
  return <>{runs.map(r => <option key={r.publication.runId} value={r.publication.runId}>{r.publication.runId} · {text(at(r.metadata, 'manifest', 'control_mode'))} · {r.publication.status}{r.metadata.publication_stage ? ` · ${text(r.metadata.publication_stage)}` : ''}</option>)}</>
}
export function PublicationNotice({ run }: { run: ResearchRun | undefined }) {
  if (!run) return null
  if (run.publication.status === 'PUBLISHED') {
    const stage = run.metadata.publication_stage
    if (stage === 'PROVISIONAL') return <DataNotice state="warning" title="Progressive analysis · provisional" description={`Gold has published measurements through simulation ${text(run.metadata.actual_cutoff)} s. Closed windows update while the simulation runs. Final trip totals and Official comparison await finalization.`} />
    if (stage === 'INTERRUPTED_PREFIX') return <DataNotice state="warning" title="Interrupted capture · available measurements retained" description={`Showing the acknowledged source prefix through ${text(run.metadata.actual_cutoff)} s. Capture is incomplete; unavailable terminal trip totals are not estimated. These are diagnostic and operational results.`} />
    if (stage === 'STOPPED_FINAL') return <DataNotice state="warning" title="Stopped run · results finalized to actual cutoff" description={`Measurements are finalized through ${text(run.metadata.actual_cutoff)} s. Choose DIAGNOSTIC or OPERATIONAL results. The planned Official experiment was stopped early.`} />
    return null
  }
  const descriptions: Record<string, string> = {
    WAITING_FOR_RUN_COMPLETION: 'Simulation has not reached a supported terminal state.',
    WAITING_FOR_SILVER: 'Waiting for a contiguous acknowledged measurement prefix in Silver.',
    WARMING_UP: `Warm-up is in progress. Analysis starts after simulation ${text(at(run.metadata, 'manifest', 'measurement', 'evaluation_start'))} s.`,
    WAITING_FOR_WINDOW: 'Warm-up is complete. Waiting for the first closed 60-second measurement window.',
    WAITING_FOR_MATERIALIZATION: 'The completed source is queued for automatic Gold materialization.',
    MATERIALIZING: 'Gold is constructing the datasets. Incomplete results remain hidden.',
    RETRYABLE_FAILURE: 'Gold encountered a retryable failure; bounded recovery is scheduled.',
    PERMANENT_FAILURE: 'Gold could not publish this source version. Inspect the reported reason.',
    INELIGIBLE: 'This run is not eligible under the existing materialization contract.',
    WRITING: 'Gold results are being materialized. Incomplete analytical rows are hidden.', REVOKED: 'This analytical publication was revoked. No older revision is substituted.',
    INVALIDATED: 'The published source or result changed. Gold will reassess the changed source before publishing another valid result.',
    NOT_MATERIALIZED: 'The run has no Gold result yet. Gold publishes closed analytical windows automatically after warm-up.',
  }
  return <DataNotice state="warning" title={`Analytical readiness: ${run.publication.status}`} description={`${descriptions[run.publication.status] ?? ''} ${run.publication.reason}`.trim()} />
}
export function RunEvidence({ run }: { run: ResearchRun | undefined }) {
  if (!run) return null
  const m = run.metadata
  return <details className="research-evidence"><summary>Run, cohort & parameter evidence</summary><dl>
    {[
      ['Simulation status', m.lifecycle_status ?? at(m, 'manifest', 'runStatus')], ['Analytical publication', run.publication.status],
      ['Strategy', at(m, 'manifest', 'control_mode')], ['Condition', at(m, 'manifest', 'measurement', 'traffic_condition')],
      ['Actual cutoff', m.actual_cutoff], ['Warm-up (s)', at(m, 'manifest', 'measurement', 'warmup_duration')],
      ['Publication stage', m.publication_stage], ['Source batch boundary', m.source_through_batch],
      ['Terminal capture complete', at(m, 'completeness', 'terminal_complete') ?? at(m, 'completeness', 'status')],
      ['Official interval (s)', `${text(at(m, 'manifest', 'measurement', 'evaluation_start'))}–${text(at(m, 'manifest', 'measurement', 'evaluation_end'))}`],
      ['Definition', m.metric_definition_version], ['Topology identity', m.topology_digest], ['Route identity', at(m, 'manifest', 'route_hash')],
      ['Demand seed', at(m, 'manifest', 'demand_seed')], ['Measurement profile', at(m, 'manifest', 'measurement', 'measurement_profile')],
      ['Engineering profile', at(m, 'engineering_parameter_profile', 'profile_id')], ['Revision', run.publication.revision], ['Result identity', run.publication.resultId],
    ].map(([label, value]) => <div key={String(label)}><dt>{String(label)}</dt><dd>{text(value)}</dd></div>)}
  </dl><p>Approved design-speed categories and flat simulation grade are model assumptions, not field-survey calibration. Default SUMO lane width is not a surveyed width. Vehicle classes use the approved research mapping.</p>
  <pre>{JSON.stringify(object(m.engineering_parameter_profile), null, 2)}</pre></details>
}
export function CohortEvidence({ row }: { row?: ResearchRow }) {
  const counts = object(row?.details.counts)
  return <div className="research-cohort">{['requested_vehicles', 'inserted_vehicles', 'completed_trips', 'unfinished_trips', 'pending_requests'].map(k => <div key={k}><span>{reason(k)}</span><strong>{text(counts[k])}</strong></div>)}</div>
}
export function EngineeringDetails({ row }: { row: ResearchRow }) {
  const engineering = object(row.details.engineering)
  const params = object(engineering.movement_parameters ?? engineering.lane_parameters)
  return <div className="research-engineering-detail"><p>{text(engineering.method)} · {text(engineering.saturation_scope)} · {text(engineering.parameter_profile)}</p>
    <dl>{['lane_id', 'outgoing_lane_id', 'movement_direction', 'shared_lane', 'lane_width_m', 'lane_width_source', 'design_speed_category', 'gradient_pct', 'gradient_source', 'turning_radius_m', 'f_b', 'f_r', 'f_d', 'saturation_headway_sec'].map(k => <div key={k}><dt>{reason(k)}</dt><dd>{text(params[k])}</dd></div>)}</dl>
    <ul>{Object.entries(row.metrics).filter(([, m]) => m.reasons.length).map(([key, m]) => <li key={key}><strong>{LABELS[key] ?? reason(key)}:</strong> {m.reasons.map(reason).join(' · ')}</li>)}</ul>
  </div>
}
export function ResearchTable({ title, rows, names, onSelect, detail = false }: { title: string; rows: ResearchRow[]; names: string[]; onSelect?: (r: ResearchRow) => void; detail?: boolean }) {
  return <Panel><PanelHeader title={title} description={`${rows.length} published scope records · missing metrics retain their applicability`} />
    {!rows.length ? <p className="research-empty">No matching published scope records for this interval.</p> : <div className="research-table-scroll"><table className="research-table"><thead><tr><th scope="col">Scope</th>{names.map(n => <th key={n} scope="col">{LABELS[n] ?? reason(n)}</th>)}{detail && <th scope="col">Engineering evidence</th>}</tr></thead><tbody>
      {rows.map(r => <tr key={`${r.scopeId}-${r.startTime}-${r.endTime}`}><th scope="row">{onSelect ? <button className="research-link" onClick={() => onSelect(r)}>{r.scopeId}</button> : r.scopeId}<small>[{r.startTime}, {r.endTime}) s</small></th>{names.map(n => <td key={n}><MetricValue compact name={n} metric={r.metrics[n]} /></td>)}
        {detail && <td><details><summary>Inspect provenance</summary><EngineeringDetails row={r} /></details></td>}</tr>)}
    </tbody></table></div>}
  </Panel>
}
export function PurposeBanner({ purpose }: { purpose: Purpose }) {
  return <StatusPill tone={purpose === 'OFFICIAL' ? 'info' : 'warning'}>{purpose === 'DIAGNOSTIC' ? 'Diagnostic · not an official experiment' : purpose.replace('_', ' · ')}</StatusPill>
}
