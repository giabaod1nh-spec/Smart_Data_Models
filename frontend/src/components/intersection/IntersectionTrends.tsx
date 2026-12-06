import { useEffect, useReducer, useState } from 'react'
import { CartesianGrid, Legend, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'
import type { RealtimeIntersectionResponse } from '@/types/realtime'
import { DETAIL_HISTORY_LIMIT, finiteNumber, recordDetailObservation, type ApproachRow, type DetailHistory } from '@/utils/intersectionDetail'

const colors = ['var(--cyan)', 'var(--yellow)', 'var(--purple)', 'var(--green)', 'var(--orange)', 'var(--blue)']
interface Props { data: RealtimeIntersectionResponse | undefined; scope: string; rows: ApproachRow[] }

export function IntersectionTrends({ data, scope, rows }: Props) {
  const [open, setOpen] = useState(false)
  const [history, record] = useReducer((previous: DetailHistory, observation: { scope: string; data: RealtimeIntersectionResponse | undefined }) =>
    recordDetailObservation(previous, observation.scope, observation.data), { scope, samples: [] })
  useEffect(() => { record({ scope, data }) }, [scope, data])
  const samples = history.scope === scope ? history.samples : []

  return <details className="id-panel id-trends" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary><span>Recent observations <small>{samples.length} / {DETAIL_HISTORY_LIMIT} snapshots</small></span><span className="id-caption">Session only</span></summary>
    {open && <><p className="id-footnote">Actual simulation timestamps only. Dots are received observations; gaps are not interpolated. Buffers reset when the run, generation or intersection changes.</p>
      {samples.length < 2 ? <p className="id-empty">Waiting for a second distinct observation. No trend is fabricated from one sample.</p> : <div className="id-trend-grid">
        {(['queue', 'vehicles', 'arrivalFlow'] as const).map(kind => <figure key={kind}><figcaption>{kind === 'queue' ? 'Spatial queue by approach · m' : kind === 'vehicles' ? 'Vehicles on approaches · veh' : 'Arrival flow · PCU/h'}</figcaption>
          <div className="id-trend-chart"><ResponsiveContainer width="100%" height="100%"><ScatterChart margin={{ top: 8, right: 12, bottom: 12, left: -15 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis type="number" dataKey="time" name="Simulation time" unit=" s" domain={['dataMin', 'dataMax']} tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
            <YAxis type="number" dataKey="value" name={kind === 'queue' ? 'Queue' : kind === 'vehicles' ? 'Vehicles' : 'Arrival flow'} tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
            <Tooltip contentStyle={{ background: 'var(--bg-elevated)', borderColor: 'var(--border)', fontSize: 11 }} />
            {kind === 'queue' ? rows.map((row, index) => <Scatter key={row.id} name={row.direction} fill={colors[index % colors.length]}
              data={samples.flatMap(sample => finiteNumber(sample.queues[row.id]) ? [{ time: sample.simulationTime, value: sample.queues[row.id] }] : [])} isAnimationActive={false} />)
              : <Scatter name={kind === 'vehicles' ? 'Vehicles' : 'Arrival flow'} fill="var(--cyan)" isAnimationActive={false}
                data={samples.flatMap(sample => finiteNumber(sample[kind]) ? [{ time: sample.simulationTime, value: sample[kind] }] : [])} />}
            {kind === 'queue' && <Legend wrapperStyle={{ fontSize: 10 }} />}
          </ScatterChart></ResponsiveContainer></div>
        </figure>)}
      </div>}
    </>}
  </details>
}
