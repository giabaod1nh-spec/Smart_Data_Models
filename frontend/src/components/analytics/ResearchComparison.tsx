import { at, text, type ResearchComparison as Comparison, type ResearchMetric } from '@/types/research'
import { LABELS } from '@/utils/researchPresentation'
import { MetricValue } from './ResearchUI'

type Delta = Comparison['metrics'][number]
const preferences: Record<string, { lower: boolean; short: string }> = {
  average_waiting_time_sec: { lower: true, short: 'waiting time' },
  average_queue_spatial_length_m: { lower: true, short: 'observed queue' },
  average_travel_time_sec: { lower: true, short: 'travel time' },
  throughput_veh_per_hour: { lower: false, short: 'throughput' },
  completion_ratio_pct: { lower: false, short: 'completion ratio' },
}
function measured(metric: ResearchMetric): number | null {
  return ['AVAILABLE', 'PARTIAL'].includes(metric.status) && typeof metric.value === 'number'
    && Number.isFinite(metric.value) && metric.value >= 0 ? metric.value : null
}
export function comparisonOutcome(delta: Delta) {
  const preference = preferences[delta.metric]
  const fixed = measured(delta.fixed), adaptive = measured(delta.adaptive)
  const partial = delta.fixed.status === 'PARTIAL' || delta.adaptive.status === 'PARTIAL'
  if (!preference || fixed === null || adaptive === null) return { tone: 'neutral', label: 'Comparison unavailable', partial, fixed, adaptive }
  const difference = adaptive - fixed
  if (difference === 0) return { tone: 'neutral', label: 'Same measured value', partial, fixed, adaptive }
  const better = preference.lower ? difference < 0 : difference > 0
  const movement = preference.lower ? (better ? 'lower' : 'higher') : (better ? 'higher' : 'lower')
  const percent = delta.improvementPct !== null && Number.isFinite(delta.improvementPct)
    ? `${Math.abs(delta.improvementPct).toFixed(2)}% ` : ''
  return { tone: better ? 'better' : 'worse', label: `Adaptive: ${percent}${movement}`, partial, fixed, adaptive }
}

export function ResearchComparison({ comparison }: { comparison: Comparison }) {
  const outcomes = comparison.metrics.map(delta => ({ delta, outcome: comparisonOutcome(delta) }))
  const traffic = outcomes.filter(({ delta }) => delta.metric !== 'completion_ratio_pct')
  const favorable = traffic.filter(({ outcome }) => outcome.tone === 'better').map(({ delta }) => preferences[delta.metric].short)
  const unfavorable = traffic.filter(({ outcome }) => outcome.tone === 'worse').map(({ delta }) => preferences[delta.metric].short)
  const partial = outcomes.some(({ outcome }) => outcome.partial)
  return <>
    <section className="research-comparison-verdict" aria-label="How to read this comparison">
      <p className="research-comparison-eyebrow">Result for this pair</p>
      <h3>{favorable.length && unfavorable.length ? 'Adaptive improves some outcomes, with a trade-off.'
        : favorable.length ? 'Adaptive has favorable measured outcomes in this pair.'
          : unfavorable.length ? 'Fixed-Time has favorable measured outcomes in this pair.' : 'No measured advantage is established.'}</h3>
      {favorable.length > 0 && <p><strong>Adaptive better:</strong> {favorable.join(', ')}.</p>}
      {unfavorable.length > 0 && <p><strong>Fixed-Time better:</strong> {unfavorable.join(', ')}.</p>}
      <p className="research-comparison-caveat">One scenario and seed pair; this does not establish an overall winner.
        {partial && ' Queue results marked PARTIAL retain measurement limits; treat their reduction as an observed estimate.'}
        {' '}Waiting and travel time describe completed trips. Read them alongside completion and unfinished trips.</p>
    </section>
    <div className="research-cohort research-comparison-cohorts">
      {([{ label: 'Fixed-Time', counts: comparison.fixedCohort }, { label: 'Adaptive', counts: comparison.adaptiveCohort }]).map(({ label, counts }) =>
        <div key={label}><strong>{label}</strong><span>Requested {text(at(counts, 'requested_vehicles'))} · completed {text(at(counts, 'completed_trips'))} · unfinished {text(at(counts, 'unfinished_trips'))}</span></div>)}
    </div>
    <div className="research-comparison-bars">{outcomes.map(({ delta, outcome }) => {
      const preference = preferences[delta.metric]
      const maximum = Math.max(outcome.fixed ?? 0, outcome.adaptive ?? 0)
      const difference = outcome.fixed !== null && outcome.adaptive !== null ? outcome.adaptive - outcome.fixed : null
      return <section className="research-comparison-metric" key={delta.metric} aria-label={LABELS[delta.metric] ?? delta.metric}>
        <div className="research-comparison-heading"><h3>{LABELS[delta.metric] ?? delta.metric}</h3>
          <span className="research-comparison-preference">{preference ? (preference.lower ? 'Lower is better ↓' : 'Higher is better ↑') : delta.unit}</span></div>
        <p className="research-comparison-unit">{delta.unit}</p>
        {([{ label: 'Fixed-Time', metric: delta.fixed, value: outcome.fixed, style: 'baseline' },
          { label: 'Adaptive', metric: delta.adaptive, value: outcome.adaptive, style: 'policy' }]).map(({ label, metric, value, style }) =>
          <div className="research-comparison-line" key={label}>
            <span className="research-comparison-label">{label}</span>
            <div className="research-comparison-track" aria-hidden="true"><i className={`research-comparison-fill research-comparison-fill--${style}`}
              style={{ width: `${value !== null && maximum > 0 ? Math.max(0, Math.min(100, value / maximum * 100)) : 0}%` }} /></div>
            <div className="research-comparison-number"><MetricValue compact name={delta.metric} metric={metric} /></div>
          </div>)}
        <p className={`research-comparison-change research-comparison-change--${outcome.tone}`}>{outcome.label}
          {outcome.partial && <span className="research-comparison-quality"> · partial measurement</span>}</p>
        {delta.metric === 'completion_ratio_pct' && difference !== null && <p className="research-comparison-detail">{difference >= 0 ? '+' : ''}{difference.toFixed(2)} percentage points; percentage above is relative to Fixed-Time.</p>}
        {outcome.tone !== 'neutral' && delta.improvementPct === null && <p className="research-comparison-detail">{delta.reason || 'Relative change unavailable.'}</p>}
      </section>
    })}</div>
  </>
}
