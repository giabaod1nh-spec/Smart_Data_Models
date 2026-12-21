import { object, type ResearchRow } from '@/types/research'
import { reason, viScope } from './presentation'

export const grades = ['A', 'B', 'C', 'D', 'E', 'F', '—']
export const thresholds = [20, 35, 50, 70, 100]
export const density = 'average_density_veh_km_lane'
export const delay = 'model_delay_sec'
const method = 'TCCS_F5_F6_PERIOD'
export const interval = (r: Pick<ResearchRow,'startTime'|'endTime'>) => r.startTime + ':' + r.endTime
export const duration = (r: ResearchRow) => r.endTime - r.startTime
export const fmt = (n?: number) => n == null || !Number.isFinite(n) ? '—' : n.toLocaleString('vi-VN', { maximumFractionDigits: 1 })
export function grade(value?: number) {
  return value == null || !Number.isFinite(value) || value < 0 ? 6 : thresholds.filter(t => value > t).length
}
export function value(row: ResearchRow, key: string) {
  const metric = row.metrics[key]
  if (key === delay && (metric?.status !== 'AVAILABLE' || metric.evidence?.method !== method)) return undefined
  const n = metric?.value
  if (key === delay && typeof n === 'number' && n < 0) return undefined
  return typeof n === 'number' && Number.isFinite(n) ? n : undefined
}

// Pool raw denominators, including partial final windows and zero speeds.
export function pooled(rows: ResearchRow[], name: string, scale = 1) {
  let total = 0, weight = 0
  for (const row of rows) {
    const m = row.metrics[name]
    if (value(row, name) == null || typeof m.numerator !== 'number' || !m.denominator) continue
    total += m.numerator
    weight += m.denominator
  }
  return weight ? total * scale / weight : undefined
}

// Keep archived observations readable, but never present pre-F.6 grades as F.6.
export function technicalRow(row: ResearchRow): ResearchRow {
  if (value(row, delay) != null) return row
  const metrics = { ...row.metrics }
  for (const key of [delay, 'los']) {
    const m = metrics[key]
    if (m && m.value != null) metrics[key] = { ...m, status: 'UNAVAILABLE', value: null, reasons: ['F6_NEW_RUN_REQUIRED'] }
  }
  return { ...row, metrics }
}

// Explicit diagnostic view. Never modify a published row or its official LOS.
export function qualifiedView(row: ResearchRow): ResearchRow {
  const m = row.metrics[delay]
  if (value(row, delay) != null || m?.evidence?.method !== method) return row
  const evidence = object(m.evidence.qualified_lanes)
  if (evidence.method !== method || evidence.status !== 'AVAILABLE' || typeof evidence.value !== 'number') return row
  return { ...row, metrics: { ...row.metrics, [delay]: { ...m, value: evidence.value, status: 'AVAILABLE', evidence } } }
}

export function laneCoverage(row: ResearchRow) {
  const valid = row.details.los_assessment_valid_lane_count
  const total = row.details.los_assessment_expected_lane_count
  return typeof total === 'number' && typeof valid === 'number' ? valid + '/' + total + ' làn đủ điều kiện' : ''
}

export function summarize(rows: ResearchRow[], speedKey: string, qualifiedOnly = false, delayKey = delay) {
  const ordered = [...rows].sort((a,b) => a.startTime - b.startTime)
  const lanes = new Map<string, { seconds: number; pcu: number; arm: string; windows: number }>()
  const times = grades.map(() => 0)
  const byTime = new Map<string, ResearchRow>()
  let validWindows = 0, longest = 0, streak = 0, previousEnd = -1
  for (const row of ordered) {
    byTime.set(interval(row), row)
    const g = delayKey !== delay && row.details.losClear === true ? 0 : grade(value(row, delayKey))
    times[g] += duration(row)
    if (row.startTime !== previousEnd) streak = 0
    streak = g === 4 || g === 5 ? streak + duration(row) : 0
    longest = Math.max(longest, streak)
    previousEnd = row.endTime
    if (g === 6 || delayKey !== delay) continue
    validWindows++
    // Average within each physical lane first. The worst lane may change over time.
    for (const [id, item] of Object.entries(object(row.metrics[delay].evidence.lane_inputs))) {
      const { delay_sec: seconds, demand_pcu: pcu, arm } = object(item)
      if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0 ||
          typeof pcu !== 'number' || !Number.isFinite(pcu) || pcu <= 0 || typeof arm !== 'string') continue
      const lane = lanes.get(id) ?? { seconds: 0, pcu: 0, arm, windows: 0 }
      lane.seconds += seconds * pcu
      lane.pcu += pcu
      lane.windows++
      lanes.set(id, lane)
    }
  }
  const critical = [...lanes].filter(([, lane]) => qualifiedOnly || lane.windows === validWindows)
    .map(([id, lane]) => ({ id, arm: lane.arm, mean: lane.seconds / lane.pcu, pcu: lane.pcu, windows: lane.windows }))
    .sort((a,b) => b.mean - a.mean || a.id.localeCompare(b.id))[0]
  const assessed = times.slice(0,6).reduce((a,b) => a+b, 0)
  return { id: ordered[0]?.scopeId, ordered, critical, times, byTime, assessed, longest,
    result: undefined as {label:string; details:string; clear:boolean; estimated:boolean; partial:boolean} | undefined,
    ef: assessed ? 100 * (times[4] + times[5]) / assessed : undefined,
    speed: pooled(rows, speedKey), density: pooled(rows, density),
    level: grade(critical?.mean) }
}

export function ranking(rows: ResearchRow[], speedKey: string, qualifiedOnly = false) {
  const scopes = new Map<string, ResearchRow[]>()
  for (const row of rows) {
    if (!scopes.has(row.scopeId)) scopes.set(row.scopeId, [])
    scopes.get(row.scopeId)!.push(row)
  }
  return [...scopes.values()].map(group => summarize(qualifiedOnly ? group.map(qualifiedView) : group, speedKey, qualifiedOnly))
    .sort((a,b) => (b.critical?.mean ?? -1) - (a.critical?.mean ?? -1) ||
      (b.ef ?? -1) - (a.ef ?? -1) || b.longest - a.longest || a.id.localeCompare(b.id))
}

export function densityStats(rows: ResearchRow[]) {
  const points = rows.map(row => value(row, density)).filter(n => n != null)
  return { max: points.length ? Math.max(...points) : undefined }
}

export type Order = 'delay' | 'density' | 'speed'
type Summary = ReturnType<typeof summarize>
export function sortValue(row: Summary, order: Order) {
  return order === 'delay' ? row.critical?.mean : row[order]
}
export function orderedBy(rows: Summary[], order: Order) {
  return [...rows].sort((a,b) => {
    const x = sortValue(a, order), y = sortValue(b, order)
    if (x == null || y == null) return Number(x == null) - Number(y == null)
    return order === 'speed' ? x-y : y-x
  })
}

export function missingDelay(row?: ResearchRow) {
  if (!row) return 'Không có bản ghi cho khoảng này'
  const m = row.metrics[delay]
  if (m?.evidence?.method !== method) {
    const reasons = m?.reasons?.map(reason).join(' ')
    return reasons || reason('F6_NEW_RUN_REQUIRED')
  }
  return [laneCoverage(row), m.reasons?.map(reason).join(' ') || 'Chưa đủ cơ sở tính độ trễ F.5–F.6'].filter(Boolean).join(' · ')
}

export function laneName(row: Summary) {
  const lane = row.critical?.id
  if (!lane) return '—'
  const index = /_(\d+)$/.exec(lane)
  return viScope(row.critical?.arm ?? row.id) + (index ? ' · Làn ' + (Number(index[1])+1) : ' · Chưa rõ số làn')
}

export function signalScope(row: ResearchRow) {
  return row.grain === 'network' ? 'Toàn vùng giám sát' : 'Giao lộ ' + viScope(row.scopeId)
}

export function modelLabel(row: ResearchRow) {
  const n = value(row, delay)
  if (n == null) return missingDelay(row)
  const e = row.metrics[delay].evidence
  return 'Trễ cơ bản ' + fmt(Number(e.base_sec)) + ' + trễ do tắc nghẽn ' + fmt(Number(e.congestion_sec)) +
    ' ≈ ' + fmt(n) + ' giây/xe · LOS ' + grades[grade(n)] + ' · Hàng chờ F.6 ' + fmt(Number(e.residual_pcu)) + ' PCU'
}
