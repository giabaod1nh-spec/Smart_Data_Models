import type { ResearchRow } from '@/types/research'
import { grade, summarize, interval } from './trafficRange'
import type { Lane, Period } from './LaneLos'

export const operationalDelay = 'operational_delay_sec'
export type LosView = { minutes: Period[] }
export function resolveLane(l: Lane) {
  if (l.los && l.delay != null) return l
  return l.estimate ? {...l, delay:l.estimate.delay, los:l.estimate.los} : l
}

export function assessment(lanes: Lane[]) {
  const valid = lanes.map(resolveLane).filter(l => l.los && grade(l.delay ?? undefined) < 6)
  const critical = valid.sort((a,b) => b.delay! - a.delay! || a.id.localeCompare(b.id)).at(0)
  const emptyCount = lanes.filter(l=>l.clear && !l.los && !l.estimate).length
  const covered = valid.length + emptyCount
  const clear = !critical && emptyCount > 0
  const estimate = critical?.estimate
  const partial = covered > 0 && covered !== lanes.length
  const source = clear ? 'A quy ước do làn trống' : !critical ? 'Chưa đủ dữ liệu'
    : estimate?.source === 'expanded' ? 'Ước tính từ '+estimate.seconds+' giây'
    : estimate?.source === 'observed' ? 'Ước tính từ tổn thất quan sát · '+estimate.vehicles+' xe'
    : 'LOS23 · '+(critical.g14 || critical.floor || critical.fit ? 'mô hình mở rộng' : 'tính trực tiếp')
  const label = source + (!estimate && valid.some(l=>l.estimate) ? ' · Có làn ước tính' : '') + (partial ? ' · Một phần' : '') + ' · ' + covered+'/'+lanes.length+' làn đã xếp mức' + (critical && emptyCount ? ' · '+emptyCount+' làn trống quy ước A' : '')
  return {critical, clear, partial, label, estimated: !!estimate || valid.some(l=>l.estimate)}
}

export function operationalRanking(view: LosView, rows: ResearchRow[], speed: string, byNode: boolean) {
  const key = (l:Lane) => byNode ? l.node : l.node+'/'+l.approach
  const scopes = [...new Set(view.minutes.flatMap(w => w.lanes.map(key)))]
  return scopes.map(scopeId => {
    const base = rows.filter(r=>r.scopeId===scopeId)
    const original = new Map(base.map(r=>[interval(r),r]))
    const samples: Lane[] = []
    function row(w:Period): ResearchRow {
      const {critical, label, estimated, partial, clear} = assessment(w.lanes.filter(l=>key(l)===scopeId))
      if (critical) samples.push(critical)
      const raw = original.get(w.start+':'+w.end)
      return {
        grain:byNode?'intersection':'direction', scopeId, startTime:w.start,endTime:w.end,
        purpose:w.end-w.start===60?'OPERATIONAL_60':'OPERATIONAL_300',
        populationScope:'LOS23', definitionVersion:'los23.v1', resultId:'', revision:0,
        ...raw,
        details:{...raw?.details,losSource:label,losClear:clear,losApprox:estimated||partial},
        metrics:{...raw?.metrics,[operationalDelay]:{
          value:critical?.delay ?? null,unit:'s/veh',population:'LOS23',numerator:null,denominator:null,
          status:!critical?'UNAVAILABLE':estimated||partial?'PARTIAL':'AVAILABLE',reasons:[],evidence:{source:label}
        }}
      }
    }
    const summary = summarize(view.minutes.map(row), speed, true, operationalDelay)
    const traffic = summarize(base, speed)
    // Each measured 60 s cell contributes once, even when the worst lane changes.
    const meanDelay = samples.length
      ? samples.reduce((sum, lane) => sum + lane.delay!, 0) / samples.length
      : undefined
    const peak = samples.sort((a, b) => b.delay! - a.delay! || a.id.localeCompare(b.id)).at(0)
    const critical = peak && {
      id: peak.id, arm: peak.node + '/' + peak.approach,
      mean: peak.delay!, windows: 1, pcu: (peak.q ?? 0) / 60,
    }
    const clear = meanDelay == null && summary.assessed > 0
    return {
      ...summary, id: scopeId, density: traffic.density, speed: traffic.speed,
      meanDelay, critical, level: clear ? 0 : grade(meanDelay),
    }
  }).sort((a, b) => (b.meanDelay ?? -1) - (a.meanDelay ?? -1)
    || a.level - b.level || a.id.localeCompare(b.id))
}
