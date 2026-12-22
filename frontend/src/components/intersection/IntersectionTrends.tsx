import { viText } from '@/components/analytics/vi/presentation'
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
    <summary><span>Số liệu gần đây <small>{samples.length} / {DETAIL_HISTORY_LIMIT} lần ghi nhận</small></span><span className="id-caption">Trong phiên này</span></summary>
    {open && <><p className="id-footnote">Mỗi điểm là một lần ghi nhận theo thời gian mô phỏng. Khoảng thiếu dữ liệu được để trống. Biểu đồ bắt đầu lại khi đổi lượt, phiên chạy hoặc giao lộ.</p>
      {samples.length < 2 ? <p className="id-empty">Đang chờ lần ghi nhận thứ hai để hiển thị diễn biến.</p> : <div className="id-trend-grid">
        {(['queue', 'vehicles', 'arrivalFlow'] as const).map(kind => <figure key={kind}><figcaption>{kind === 'queue' ? 'Chiều dài hàng chờ theo hướng vào (m)' : kind === 'vehicles' ? 'Số xe trên các hướng vào (xe)' : 'Lưu lượng xe đến (PCU/giờ)'}</figcaption>
          <div className="id-trend-chart"><ResponsiveContainer width="100%" height="100%"><ScatterChart margin={{ top: 8, right: 12, bottom: 12, left: -15 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis type="number" dataKey="time" name="Thời gian mô phỏng" unit=" s" domain={['dataMin', 'dataMax']} tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
            <YAxis type="number" dataKey="value" name={kind === 'queue' ? 'Hàng chờ (m)' : kind === 'vehicles' ? 'Số xe' : 'Lưu lượng đến (PCU/giờ)'} tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
            <Tooltip contentStyle={{ background: 'var(--bg-elevated)', borderColor: 'var(--border)', fontSize: 11 }} />
            {kind === 'queue' ? rows.map((row, index) => <Scatter key={row.id} name={'Hướng ' + viText(row.direction)} fill={colors[index % colors.length]}
              data={samples.flatMap(sample => finiteNumber(sample.queues[row.id]) ? [{ time: sample.simulationTime, value: sample.queues[row.id] }] : [])} isAnimationActive={false} />)
              : <Scatter name={kind === 'vehicles' ? 'Số xe' : 'Lưu lượng đến (PCU/giờ)'} fill="var(--cyan)" isAnimationActive={false}
                data={samples.flatMap(sample => finiteNumber(sample[kind]) ? [{ time: sample.simulationTime, value: sample[kind] }] : [])} />}
            {kind === 'queue' && <Legend wrapperStyle={{ fontSize: 10 }} />}
          </ScatterChart></ResponsiveContainer></div>
        </figure>)}
      </div>}
    </>}
  </details>
}
