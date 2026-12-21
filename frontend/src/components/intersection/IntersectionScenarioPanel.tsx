import { useState } from 'react'
import { setScenario } from '@/api/controlApi'
import { formatScenarioLabel } from '@/transforms/realtimeTransforms'
import { useDetailCommand } from '@/hooks/useDetailCommand'
import type { DetailScenarioCatalog } from '@/hooks/useIntersectionControlContext'
import { DetailConfirmDialog, DetailSection } from './DetailPrimitives'

export function IntersectionScenarioPanel({ intersectionId, currentScenario, networkDemand, catalog, controlsReady, controlMessage, onAccepted, snapshotUpdatedAt }: {
  intersectionId: string; currentScenario: string | null; networkDemand: string | null
  catalog: DetailScenarioCatalog | undefined; controlsReady: boolean; controlMessage: string; onAccepted: () => void
  snapshotUpdatedAt: number
}) {
  const [selected, setSelected] = useState('')
  const [confirming, setConfirming] = useState(false)
  const command = useDetailCommand(onAccepted, { scenario: { value: currentScenario, updatedAt: snapshotUpdatedAt } })
  const options = [...new Map((catalog?.available ?? []).filter(item => typeof item.id === 'string').map(item => [item.id, item])).values()]
  const supported = options.some(item => item.id === selected)
  const target = intersectionId.replace('urn:ngsi-ld:Intersection:', '')
  const isDemand = ['normal', 'peak', 'oversaturated'].includes(selected)
  const disabled = !controlsReady || command.pending
  const scope = isDemand
    ? `Demand sources assigned to intersection ${target}; vehicles can continue through the network.`
    : `Condition at intersection ${target}; its traffic effects may propagate downstream.`

  return <DetailSection title="Scenario control" description="Choose only actions advertised by the running engine.">
    <p className="id-control-status" role="status">{controlsReady ? 'Control engine connected · current run verified' : controlMessage}</p>
    <div className="id-scenario-context"><div><span>Observed condition</span><strong>{currentScenario ? formatScenarioLabel(currentScenario) : 'Unavailable'}</strong></div>
      <div><span>Network demand configuration</span><strong>{networkDemand ?? 'Unavailable'}</strong></div><div><span>Action target</span><strong>Intersection {target}</strong></div></div>
    <div className="id-scenario-form"><label>Available condition<select aria-label="Available condition" value={selected} onChange={event => setSelected(event.target.value)} disabled={disabled || !options.length}>
      <option value="">Choose a condition</option>{options.map(item => <option key={item.id} value={item.id}>{formatScenarioLabel(item.id)}</option>)}
    </select></label><button className="id-button id-button-primary" disabled={disabled || !supported} onClick={() => setConfirming(true)}>Review change</button></div>
    <p className="id-footnote">{selected ? scope : controlMessage} The network demand configuration above is separate from this targeted action.</p>
    {!options.length && <p className="id-footnote">No scenario actions are available until the engine reports its capabilities.</p>}
    {command.pending && <p role="status" className="id-feedback">Waiting for the engine response…</p>}
    {command.feedback && <p role="status" className={`id-feedback ${command.feedback.phase === 'failed' ? 'is-error' : ''}`}>{command.feedback.message}</p>}
    {confirming && <DetailConfirmDialog title={`Apply ${formatScenarioLabel(selected)}?`} onCancel={() => setConfirming(false)} onConfirm={() => {
      if (disabled || !supported) return
      setConfirming(false)
      void command.execute(`Scenario → ${selected}`, () => setScenario(selected, intersectionId), { field: 'scenario', value: selected })
    }}><p>{scope}</p><p>The backend validates supported combinations and lane requirements. Changing conditions during a run may affect research comparability; start a separate experiment when comparing strategies.</p></DetailConfirmDialog>}
  </DetailSection>
}
