import type { ApproachRow } from '@/utils/intersectionDetail'
import { finiteNumber } from '@/utils/intersectionDetail'
import { DetailSection, DetailValue, SignalState } from './DetailPrimitives'

export function ApproachMonitoringTable({ rows, loading }: { rows: ApproachRow[]; loading: boolean }) {
  return <DetailSection title="Approach monitoring" description={`${rows.length} reported approaches · measurements from the same intersection observation`}
    action={<span className="id-caption">— unavailable · 0 measured zero</span>}>
    {loading ? <p className="id-empty">Loading approach measurements…</p> : !rows.length ? <p className="id-empty">Approach topology is not available in this observation.</p> :
      <table className="id-approach-table">
        <caption className="sr-only">Current vehicles, arrival flow, spatial queue, waiting vehicles and reported signals by approach.</caption>
        <thead><tr><th scope="col">Approach</th><th scope="col">Vehicles <small>veh</small></th><th scope="col">Arrival flow <small>PCU/h</small></th>
          <th scope="col">Spatial queue <small>m</small></th><th scope="col">Waiting <small>veh</small></th><th scope="col">Reported signal</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.id}>
          <th scope="row"><strong>{row.direction}</strong><small>{row.sensor ? 'Approach sensor' : 'Awaiting sensor observation'}</small></th>
          <td data-label="Vehicles (veh)"><DetailValue value={row.sensor?.vehicleCount} /></td>
          <td data-label="Arrival flow (PCU/h)"><DetailValue value={finiteNumber(row.sensor?.arrivalRatePcuPerSec) ? row.sensor.arrivalRatePcuPerSec * 3600 : null} /></td>
          <td data-label="Spatial queue (m)"><DetailValue value={row.sensor?.queueLength} decimals={1} /></td>
          <td data-label="Waiting (veh)"><DetailValue value={row.sensor?.waitingVehicleCount} /></td>
          <td data-label="Reported signal"><div className="id-signal-list">{row.signals.length
            ? row.signals.map((light, index) => <SignalState key={light.id ?? index} status={light.currentStatus} />)
            : <SignalState status={null} />}</div></td>
        </tr>)}</tbody>
      </table>}
    <p className="id-footnote">Signal states describe the published approach signal. Movement-level permissions are not inferred from a single color.</p>
  </DetailSection>
}
