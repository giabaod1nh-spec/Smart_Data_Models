import type { IntersectionResponse } from '@/types/realtime'
import { formatAnomalyScore } from '@/transforms/realtimeTransforms'
import { DetailSection } from './DetailPrimitives'

const booleanLabel = (value: boolean | null | undefined, yes: string, no: string) => value == null ? 'Unavailable' : value ? yes : no

export function IntersectionConditionsPanel({ intersection }: { intersection: IntersectionResponse | null | undefined }) {
  const conditions = [
    ['Traffic status', intersection?.overallTrafficStatus ?? 'Unavailable'],
    ['Derived state', intersection?.derivedTrafficState?.replaceAll('_', ' ') ?? 'Unavailable'],
    ['Spillback', booleanLabel(intersection?.hasSpillback, 'Detected', 'Not detected')],
    ['Intersection box', booleanLabel(intersection?.isBoxBlocked, 'Blocked', 'Not blocked')],
    ['Incident', booleanLabel(intersection?.hasActiveIncident, 'Active incident', 'None reported')],
  ]
  return <DetailSection title="Traffic conditions" description="Reported conditions at this intersection; no network-level substitution.">
    <dl className="id-condition-list">{conditions.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {(intersection?.probableCauseType || intersection?.affectedBy) && <p className="id-footnote">Reported cause: {intersection.probableCauseType ?? 'Unspecified'}{intersection.affectedBy ? ` · affected by ${intersection.affectedBy}` : ''}</p>}
    <details className="id-disclosure"><summary>Model diagnostics</summary>
      <dl className="id-condition-list"><div><dt>RF prediction</dt><dd>{intersection?.anomalyLabel ?? 'Unavailable'}</dd></div>
        <div><dt>Anomaly score · 1 − P(NORMAL)</dt><dd>{formatAnomalyScore(intersection?.anomalyScore)}</dd></div></dl>
      <p className="id-footnote">Optional Random Forest output, not a measured traffic KPI or a TCCS assessment. No prediction is available unless the model is enabled, loaded and has sufficient observations.</p>
    </details>
  </DetailSection>
}
