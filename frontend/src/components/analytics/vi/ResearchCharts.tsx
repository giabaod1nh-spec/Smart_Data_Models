import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, BarChart, Bar, Legend } from 'recharts'
import { operationalDelay } from './operationalLos'
import { ReferenceLine } from 'recharts'
import { fmt, delay, value, signalScope, thresholds } from './trafficRange'
import { ChartWrapper } from './ChartWrapper'
import { LABELS, viText } from './presentation'
import { object, type ResearchRow } from '@/types/research'

const tooltipNumber = (n: unknown) => typeof n === 'number' ? n.toLocaleString('vi-VN', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : '—'
const colors = ['#35BCE8', '#F3B84B', '#6E8BFF', '#35C98A']
export function ResearchTrend({ title, rows, names, unit }: { title: string; rows: ResearchRow[]; names: string[]; unit: string }) {
  const data: Record<string, string | number | null>[] = []
  const ordered = [...rows].sort((a, b) => a.startTime - b.startTime)
  for (let i = 0; i < ordered.length; i++) {
    const r = ordered[i]
    if (i && ordered[i - 1].endTime < r.startTime) data.push({ time: ordered[i - 1].endTime, ...Object.fromEntries(names.map(n => [n, null])) })
    data.push({ time: r.startTime, interval: `[${r.startTime}, ${r.endTime}) s`, quality: names[0] === operationalDelay ? String(r.details.losSource) : names.some(n => r.metrics[n]?.status === 'PARTIAL') ? 'Dữ liệu một phần' : 'Có dữ liệu',
      ...Object.fromEntries(names.map(n => [n, value(r, n) ?? null])) })
  }
  const isDelay = names[0] === delay || names[0] === operationalDelay
  return <ChartWrapper id={`trend-${rows[0]?.grain}-${names[0]}`} title={title} subtitle={isDelay ? 'Giây/xe · trục ngang là giây mô phỏng · ngưỡng LOS xe cơ giới 20, 35, 50, 70 và 100' : `${unit} · trục ngang là giây bắt đầu khoảng đo`} isEmpty={!rows.some(r => names.some(n => value(r, n) != null))} height={240}>
    <ResponsiveContainer width="100%" height={240}><LineChart data={data} margin={{ top: 12, right: 16, left: 8, bottom: 16 }}>
      <CartesianGrid stroke="#223140" vertical={false} /><XAxis type="number" domain={['dataMin', 'dataMax']} dataKey="time" tick={{ fill: '#A8B5C3', fontSize: 11 }} tickFormatter={t => t + " s"} />
      <YAxis tick={{ fill: '#A8B5C3', fontSize: 11 }} width={52} /><Tooltip formatter={tooltipNumber} contentStyle={{ background: '#111C27', borderColor: '#223140', color: '#F1F5F9' }} labelFormatter={(_, entries) => `${entries?.[0]?.payload?.interval ?? ''} · ${entries?.[0]?.payload?.quality ?? ''}`} />
      {isDelay && thresholds.map(t => <ReferenceLine key={t} y={t} ifOverflow="extendDomain" stroke="#ac8b50" strokeDasharray="4 5" label={{ value: t, fill: '#f3b84b', position: 'insideRight', fontSize: 10 }} />)}
      {names.length > 1 && <Legend verticalAlign="top" wrapperStyle={{ fontSize: 11, paddingBottom: 12 }} />}{names.map((name, i) => <Line key={name} dataKey={name} name={name===operationalDelay?'Độ trễ vận hành':LABELS[name]} unit={` ${unit}`} type="linear" connectNulls={false} stroke={colors[i]} strokeWidth={2} isAnimationActive={false} dot={{ r: 4 }} />)}
    </LineChart></ResponsiveContainer>
  </ChartWrapper>
}
export function DirectionChart({ rows, names, title, unit }: { rows: ResearchRow[]; names: string[]; title: string; unit: string }) {
  return <ChartWrapper id={`direction-${names[0]}`} title={title} subtitle={unit} isEmpty={!rows.length} height={240}>
    <ResponsiveContainer width="100%" height={240}><BarChart data={rows.map(r => ({ scope: viText(r.scopeId.split('/').at(-1)), ...Object.fromEntries(names.map(n => [n, r.metrics[n]?.value ?? null])) }))} margin={{ top: 10, right: 12, bottom: 5, left: 0 }}>
      <CartesianGrid stroke="#223140" vertical={false} /><XAxis dataKey="scope" tick={{ fill: '#A8B5C3', fontSize: 11 }} /><YAxis tick={{ fill: '#A8B5C3', fontSize: 11 }} /><Tooltip formatter={tooltipNumber} contentStyle={{ background: '#111C27', borderColor: '#223140' }} /><Legend wrapperStyle={{ fontSize: 11 }} />
      {names.map((n, i) => <Bar key={n} dataKey={n} name={LABELS[n]} fill={colors[i]} unit={` ${unit}`} isAnimationActive={false} />)}
    </BarChart></ResponsiveContainer>
  </ChartWrapper>
}
export function SignalService({ row }: { row?: ResearchRow }) {
  const names = ['protected_green_sec', 'permissive_green_sec', 'red_sec', 'yellow_sec']
  if (!row) return <p className="research-empty">Chưa có dữ liệu tín hiệu cho phạm vi đã chọn.</p>
  const expected = Number(row.details.expected_signal_link_duration_sec)
  const observed = Number(row.details.observed_signal_link_duration_sec)
  const measured = expected > 0 && typeof row.details.observed_signal_link_duration_sec === 'number' && Number.isFinite(observed)
  const complete = measured && Math.abs(expected-observed) < 1e-6 && names.every(n => row.metrics[n]?.status === 'AVAILABLE')
  return <div className="research-service">
    <small>{signalScope(row)} · [{row.startTime}, {row.endTime}) s · {fmt(row.endTime-row.startTime)} giây mô phỏng</small>
    {names.map((n, i) => <div key={n}>
      <span style={{ color: ['#35C98A', '#35BCE8', '#F06464', '#F3B84B'][i] }}>{viText(n)}</span>
      <strong>{typeof row.metrics[n]?.value === 'number' ? row.metrics[n].value.toLocaleString('vi-VN', { maximumFractionDigits: 3 }) : '—'}</strong>
    </div>)}
    <small>{measured ? 'Đã quan sát ' + fmt(observed) + ' / ' + fmt(expected) + ' liên kết·giây (' + fmt(100*observed/expected) + '%).' : 'Chưa xác định được độ bao phủ tín hiệu.'}
      {!complete && ' Thiếu dữ liệu tín hiệu. Các số chỉ phản ánh phần đã ghi nhận, kể cả giá trị 0.'}
      {' '}Hai liên kết cùng xanh 10 giây đóng góp 20 liên kết·giây.</small>
  </div>
}

export function VehicleComposition({ rows }: { rows: ResearchRow[] }) {
  const classes = [...new Set(rows.flatMap(r => Object.keys(object(r.details.vehicle_class_sample_counts))))]
  const data = rows.map(r => ({ scope: viText(r.scopeId.split('/').at(-1)), ...object(r.details.vehicle_class_sample_counts) }))
  return <ChartWrapper id="vehicle-composition" title="Thành phần phương tiện theo hướng vào" subtitle="Số mẫu quan sát theo loại xe trong vùng đo; một xe có thể xuất hiện trong nhiều mẫu" isEmpty={!classes.length} height={240}>
    <ResponsiveContainer width="100%" height={240}><BarChart data={data} margin={{ top: 10, right: 12, bottom: 5, left: 0 }}>
      <CartesianGrid stroke="#223140" vertical={false} /><XAxis dataKey="scope" tick={{ fill: '#A8B5C3', fontSize: 11 }} /><YAxis tick={{ fill: '#A8B5C3', fontSize: 11 }} /><Tooltip formatter={tooltipNumber} contentStyle={{ background: '#111C27', borderColor: '#223140' }} /><Legend wrapperStyle={{ fontSize: 11 }} />
      {classes.map((name, i) => <Bar key={name} dataKey={name} name={viText(name)} stackId="composition" fill={colors[i % colors.length]} isAnimationActive={false} />)}
    </BarChart></ResponsiveContainer>
  </ChartWrapper>
}
