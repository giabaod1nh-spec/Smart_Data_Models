import { useState } from 'react'
import type { TrafficLightResponse } from '@/types/realtime'
import { CONTROL_MODES, CONTROL_MODE_LABELS, PHASE_IDS, PHASE_LABELS, GREEN_DURATION_MIN, GREEN_DURATION_MAX, type ControlMode, type PhaseId } from '@/types/control'
import { setControlMode, setGreenDuration, setPhase } from '@/api/controlApi'
import { formatPhaseLabel, normalizeCardinalDirection } from '@/transforms/realtimeTransforms'
import { useDetailCommand } from '@/hooks/useDetailCommand'
import { finiteNumber } from '@/utils/intersectionDetail'
import { DetailConfirmDialog, DetailSection, DetailValue, SignalState } from './DetailPrimitives'

interface Props {
  intersectionId: string
  lights: TrafficLightResponse[]
  phase: string | null
  mode: string | null
  controlsReady: boolean
  controlMessage: string
  onAccepted: () => void
  snapshotUpdatedAt: number
  controlUpdatedAt: number
}
type Proposal = { kind: 'mode'; value: ControlMode } | { kind: 'phase'; value: PhaseId } | { kind: 'duration'; value: number }

export function IntersectionSignalPanel({ intersectionId, lights, phase, mode, controlsReady, controlMessage, onAccepted, snapshotUpdatedAt, controlUpdatedAt }: Props) {
  const [selectedMode, setSelectedMode] = useState<ControlMode | ''>('')
  const [selectedPhase, setSelectedPhase] = useState<PhaseId | ''>('')
  const [duration, setDuration] = useState('')
  const [proposal, setProposal] = useState<Proposal | null>(null)
  const command = useDetailCommand(onAccepted, {
    mode: { value: mode, updatedAt: controlUpdatedAt },
    phase: { value: phase, updatedAt: snapshotUpdatedAt },
    duration: { value: lights[0]?.greenDurationCurrent, updatedAt: snapshotUpdatedAt },
  })
  const disabled = !controlsReady || command.pending
  const seconds = Number(duration)
  const durationValid = duration !== '' && Number.isInteger(seconds) && seconds >= GREEN_DURATION_MIN && seconds <= GREEN_DURATION_MAX
  const uniqueModes = [...new Set(lights.flatMap(light => light.timingMode ? [light.timingMode] : []))]
  const shownMode = mode ?? (uniqueModes.length ? uniqueModes.join(' / ') : null)

  function confirm() {
    if (!proposal || disabled) return
    const action = proposal
    setProposal(null)
    if (action.kind === 'mode') void command.execute(`Control mode → ${action.value}`, () => setControlMode(action.value), { field: 'mode', value: action.value })
    if (action.kind === 'phase') void command.execute(`Phase → ${action.value}`, () => setPhase(intersectionId, action.value), { field: 'phase', value: action.value })
    if (action.kind === 'duration') void command.execute(`Configured green → ${action.value} s`, () => setGreenDuration(intersectionId, action.value), { field: 'duration', value: action.value })
  }

  return <DetailSection title="Signal control" description="Reported signal states and explicit engine commands; traffic measurements remain separate.">
    <p className="id-control-status" role="status">{controlsReady ? 'Control engine connected · current run verified' : controlMessage}</p>
    <dl className="id-signal-context">
      <div><dt>Current phase</dt><dd>{phase ? formatPhaseLabel(phase) : 'Unavailable'}</dd></div>
      <div><dt>Controller mode</dt><dd>{shownMode ?? 'Unavailable'}</dd></div>
      <div><dt>Time remaining</dt><dd className="id-unavailable">Not reported</dd></div>
      <div><dt>Next phase</dt><dd className="id-unavailable">Not reported</dd></div>
    </dl>
    <p className="id-footnote">The current observation contract does not report remaining duration or next phase. No countdown is simulated.</p>
    <div className="id-light-grid">{lights.map((light, index) => <div className="id-light-row" key={light.id ?? index}>
      <div><strong>{normalizeCardinalDirection(light.trafficDirection)}</strong><small>{light.currentPhase ?? 'Phase unavailable'}</small></div>
      <SignalState status={light.currentStatus} />
      <span className="id-caption">Configured G/Y/R: <DetailValue value={light.greenDurationCurrent} /> / <DetailValue value={light.yellowDuration} /> / <DetailValue value={light.redDurationCurrent} /> s</span>
    </div>)}</div>
    {!lights.length && <p className="id-empty">No signal observation available yet.</p>}
    <details className="id-disclosure"><summary>Adjust signal settings</summary>
      <p className="id-footnote">{controlMessage} Control mode applies to the simulation network. Phase and green duration target this intersection.</p>
      <div className="id-control-form">
        <label>Network control mode<select aria-label="Network control mode" value={selectedMode} onChange={event => setSelectedMode(event.target.value as ControlMode)} disabled={disabled}>
          <option value="">Choose a mode</option>{CONTROL_MODES.map(value => <option key={value} value={value}>{CONTROL_MODE_LABELS[value]}</option>)}
        </select></label>
        <button className="id-button" disabled={disabled || !selectedMode} onClick={() => selectedMode && setProposal({ kind: 'mode', value: selectedMode })}>Change network mode</button>
        <label>Manual phase<select aria-label="Manual phase" value={selectedPhase} onChange={event => setSelectedPhase(event.target.value as PhaseId)} disabled={disabled || mode !== 'MANUAL'}>
          <option value="">Choose a phase</option>{PHASE_IDS.map(value => <option key={value} value={value}>{PHASE_LABELS[value]}</option>)}
        </select></label>
        <button className="id-button" disabled={disabled || mode !== 'MANUAL' || !selectedPhase} onClick={() => selectedPhase && setProposal({ kind: 'phase', value: selectedPhase })}>Apply manual phase</button>
        <label>Configured green · seconds<input aria-label="Configured green seconds" type="number" min={GREEN_DURATION_MIN} max={GREEN_DURATION_MAX} step={1}
          value={duration} placeholder={finiteNumber(lights[0]?.greenDurationCurrent) ? String(lights[0].greenDurationCurrent) : '10–120'}
          disabled={disabled || mode === 'ADAPTIVE' || mode === 'MANUAL'} onChange={event => setDuration(event.target.value)} /></label>
        <button className="id-button" disabled={disabled || !durationValid || mode === 'ADAPTIVE' || mode === 'MANUAL'} onClick={() => setProposal({ kind: 'duration', value: seconds })}>Apply green duration</button>
      </div>
      <p className="id-footnote">Manual phase actions use the existing N/S–E/W command vocabulary. They do not imply movement-level permissions.</p>
    </details>
    {command.pending && <p className="id-feedback" role="status">Sending command…</p>}
    {command.feedback && <p className={`id-feedback ${command.feedback.phase === 'failed' ? 'is-error' : ''}`} role="status">{command.feedback.label}: {command.feedback.message}</p>}
    {proposal && <DetailConfirmDialog title="Confirm signal change" onCancel={() => setProposal(null)} onConfirm={confirm}>
      <p>{proposal.kind === 'mode' ? `Change the entire simulation network to ${proposal.value}?` : proposal.kind === 'phase' ? `Request ${proposal.value} at this intersection?` : `Set this intersection's configured green duration to ${proposal.value} seconds?`}</p>
      <p>Changing an active research run may affect its comparability. This does not create a new experiment or publication.</p>
    </DetailConfirmDialog>}
  </DetailSection>
}
