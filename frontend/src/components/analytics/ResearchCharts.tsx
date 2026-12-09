import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, BarChart, Bar, Legend } from 'recharts'
import { ChartWrapper } from '@/components/charts/ChartWrapper'
import { LABELS } from '@/utils/researchPresentation'
import { object, type ResearchRow } from '@/types/research'

const colors = ['#35BCE8', '#F3B84B', '#6E8BFF', '#35C98A']
export function ResearchTrend({ title, rows, names, unit }: { title: string; rows: ResearchRow[]; names: string[]; unit: string }) {
  const data: Record<string, string | number | null>[] = []
  const ordered = [...rows].sort((a, b) => a.startTime - b.startTime)
  for (let i = 0; i < ordered.length; i++) {
    const r = ordered[i]
    if (i && ordered[i - 1].endTime < r.startTime) data.push({ time: ordered[i - 1].endTime, ...Object.fromEntries(names.map(n => [n, null])) })
    data.push({ time: r.startTime, interval: `[${r.startTime}, ${r.endTime}) s`, quality: names.some(n => r.metrics[n]?.status === 'PARTIAL') ? 'PARTIAL' : 'AVAILABLE',
      ...Object.fromEntries(names.map(n => [n, typeof r.metrics[n]?.value === 'number' ? r.metrics[n].value : null])) })
  }
  return <ChartWrapper id={`trend-${names[0]}`} title={title} subtitle={`${unit} · original published windows; dots retain PARTIAL quality`} isEmpty={!rows.length} height={210}>
    <ResponsiveContainer width="100%" height={210}><LineChart data={data} margin={{ top: 12, right: 16, left: 8, bottom: 12 }}>
      <CartesianGrid stroke="#223140" vertical={false} /><XAxis type="number" domain={['dataMin', 'dataMax']} dataKey="time" tick={{ fill: '#A8B5C3', fontSize: 11 }} label={{ value: 'Simulation time (s)', position: 'insideBottom', offset: -10, fill: '#A8B5C3', fontSize: 10 }} />
      <YAxis tick={{ fill: '#A8B5C3', fontSize: 11 }} width={52} /><Tooltip contentStyle={{ background: '#111C27', borderColor: '#223140', color: '#F1F5F9' }} labelFormatter={(_, entries) => `${entries?.[0]?.payload?.interval ?? ''} · ${entries?.[0]?.payload?.quality ?? ''}`} />
      <Legend wrapperStyle={{ fontSize: 11 }} />{names.map((name, i) => <Line key={name} dataKey={name} name={LABELS[name]} unit={` ${unit}`} type="linear" connectNulls={false} stroke={colors[i]} strokeWidth={2} isAnimationActive={false} dot={{ r: 4 }} />)}
    </LineChart></ResponsiveContainer>
  </ChartWrapper>
}
export function DirectionChart({ rows, names, title, unit }: { rows: ResearchRow[]; names: string[]; title: string; unit: string }) {
  return <ChartWrapper id={`direction-${names[0]}`} title={title} subtitle={unit} isEmpty={!rows.length} height={210}>
    <ResponsiveContainer width="100%" height={210}><BarChart data={rows.map(r => ({ scope: r.scopeId.split('/').at(-1), ...Object.fromEntries(names.map(n => [n, r.metrics[n]?.value ?? null])) }))} margin={{ top: 10, right: 12, bottom: 5, left: 0 }}>
      <CartesianGrid stroke="#223140" vertical={false} /><XAxis dataKey="scope" tick={{ fill: '#A8B5C3', fontSize: 11 }} /><YAxis tick={{ fill: '#A8B5C3', fontSize: 11 }} /><Tooltip contentStyle={{ background: '#111C27', borderColor: '#223140' }} /><Legend wrapperStyle={{ fontSize: 11 }} />
      {names.map((n, i) => <Bar key={n} dataKey={n} name={LABELS[n]} fill={colors[i]} unit={` ${unit}`} isAnimationActive={false} />)}
    </BarChart></ResponsiveContainer>
  </ChartWrapper>
}
export function SignalService({ row }: { row?: ResearchRow }) {
  const names = ['protected_green_sec', 'permissive_green_sec', 'red_sec', 'yellow_sec']
  return <div className="research-service">{names.map((n, i) => <div key={n}><span style={{ color: ['#35C98A', '#35BCE8', '#F06464', '#F3B84B'][i] }}>{n.replaceAll('_', ' ')}</span><strong>{typeof row?.metrics[n]?.value === 'number' ? row.metrics[n].value.toLocaleString('en-US', { maximumFractionDigits: 2 }) : 'N/A'}</strong></div>)}<small>Aggregated physical-link-seconds, not wall-clock green or effective green.</small></div>
}

export function VehicleComposition({ rows }: { rows: ResearchRow[] }) {
  const classes = [...new Set(rows.flatMap(r => Object.keys(object(r.details.vehicle_class_sample_counts))))]
  const data = rows.map(r => ({ scope: r.scopeId.split('/').at(-1), ...object(r.details.vehicle_class_sample_counts) }))
  return <ChartWrapper id="vehicle-composition" title="Observed vehicle composition by approach" subtitle="Vehicle-sample counts in monitored zones, not distinct network vehicles" isEmpty={!classes.length} height={210}>
    <ResponsiveContainer width="100%" height={210}><BarChart data={data} margin={{ top: 10, right: 12, bottom: 5, left: 0 }}>
      <CartesianGrid stroke="#223140" vertical={false} /><XAxis dataKey="scope" tick={{ fill: '#A8B5C3', fontSize: 11 }} /><YAxis tick={{ fill: '#A8B5C3', fontSize: 11 }} /><Tooltip contentStyle={{ background: '#111C27', borderColor: '#223140' }} /><Legend wrapperStyle={{ fontSize: 11 }} />
      {classes.map((name, i) => <Bar key={name} dataKey={name} stackId="composition" fill={colors[i % colors.length]} isAnimationActive={false} />)}
    </BarChart></ResponsiveContainer>
  </ChartWrapper>
}
