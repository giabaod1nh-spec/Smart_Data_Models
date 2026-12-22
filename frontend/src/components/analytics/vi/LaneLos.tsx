import { approachLabel, stopLaneLabel } from '@/utils/operationsLabels'
import { assessment, resolveLane } from './operationalLos'
import { TrafficOverview, type OverviewData } from './TrafficOverview'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { httpClient } from '@/api/httpClient'
import { useResearchDataset } from '@/api/researchApi'
import { delay, grade, grades, value } from './trafficRange'
import { levels } from '@/utils/roadReadings'
import './laneLos.css'

type Grade = { los: string | null; delay: number | null; reasons: string[]; floor: boolean; fit: boolean; g14: boolean }
export type Lane = Grade & { clear?:boolean; estimate?:{source:'observed'|'expanded'; seconds:number; vehicles?:number; delay:number; los:string}; id: string; node: string; approach: string; served: number; q: number | null; capacity?: number | null }
export type Period = { conditions?: Record<string,string[]>; start: number; end: number; lanes: Lane[] }
type Snapshot = {
  operational?: Snapshot
  schema: string; progressive?: boolean; conditions?: Period["conditions"]; seconds: number; demand: { simulation_run_id?: string }; windows?: Period[]
  lanes: (Lane & { stages: { report: Grade } })[]
}
type Run = { progressive?: boolean; id: string; all: Period; windows: Period[] }
const colors: Record<string,string> = {A:'#46d8a1', B:'#97d974', C:'#f3d467', D:'#ffa954', E:'#fc7373', F:'#df83bf'}
const reasons: Record<string,string> = {
  SIGNAL_MISMATCH:'Tín hiệu khác chu kỳ FIXED', NON_FIXED:'Không dùng chu kỳ cố định',
  FRAME_GAP:'Thiếu bước mô phỏng', DISRUPTED_RUN:'Xe bị dịch chuyển trong mô phỏng',
  UNRESOLVED_ROUTE:'Chưa xác định tuyến xe', LOST_VEHICLE:'Mất dấu xe trong vùng đo',
  UNRESOLVED_CROSSING:'Chưa xác định lượt qua vạch', BALANCE:'Chưa cân bằng lượt xe',
  NO_DEMAND:'Không có nhu cầu ròng', INITIAL_QUEUE:'Hàng chờ tồn đầu kỳ',
  UNRESOLVED_TRANSFER:'Chuyển làn chưa cân bằng', DIFFERENT_SERVICE_WINDOWS:'Khác khoảng xanh',
  F32_OPPOSING_FLOW:'Thiếu số đo dòng đối diện', F5_OUTSIDE_DOMAIN:'Ngoài miền tính trễ F.5',
  TANGENT_INSCRIBED_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN:'Ngoài miền Hình 38',
}
const fmt = (v?: number|null) => v == null ? '—' : v.toLocaleString('vi-VN',{maximumFractionDigits:2})
const arm = (l: Lane) => l.node+'/'+l.approach
export function useLaneRun(id?: string) {
  const query = useQuery<Run|null>({queryKey:['los23',id],enabled:!!id,retry:false,staleTime:3000,
    refetchInterval: q => q.state.data?.progressive ? 3000 : q.state.data?.windows.length ? false : 5000,
    queryFn:async ({signal}):Promise<Run|null> => {
      const {data} = await httpClient.get<{data:{snapshot:Snapshot}[]}>('/api/analytics/los23',{params:{runId:id},signal})
      const published = data.data.find(r => r.snapshot.demand.simulation_run_id===id)?.snapshot
      const s = published?.operational ?? published
      if (!id || !s || s.demand.simulation_run_id!==id || s.schema!=='los23.v1' || s.lanes.length!==23) return null
      const all = {conditions:s.conditions,start:0,end:s.seconds,lanes:s.lanes.map(l => ({...l,...l.stages.report}))}
      return {id,all,progressive:published?.progressive,windows:s.windows ?? []}
    }})
  return query.data
}

export function worst(lanes: Lane[]) {
  if (!lanes.length || lanes.some(l=>!l.los || l.delay==null)) return undefined
  return lanes.reduce((a,b)=>a.delay! >= b.delay! ? a : b)
}

function note(l: Lane) {
  if (l.clear || l.estimate) return assessment([l]).label
  if (!l.los) return l.reasons.map(k=>reasons[k] ?? k).join(' · ') || 'Chưa đủ dữ liệu'
  return [l.fit && 'Kasa',l.floor && 'Ngưỡng 8 m',l.g14 && 'G.14'].filter(Boolean).join(' · ') || 'Nghiêm ngặt'
}

function LaneTable({lanes,operational=false}:{lanes:Lane[];operational?:boolean}) {
  const display = operational ? lanes.map(resolveLane) : lanes.map(l=>({...l,clear:false,estimate:undefined}))
  return <div className="lane-scroll"><table><thead><tr>
    {['Làn (đếm từ phải theo chiều xe chạy)','Xe qua vạch','Lưu lượng đến (PCU/giờ)','Độ trễ (giây/xe)','LOS','Cơ sở tính'].map(h=><th key={h}>{h}</th>)}
  </tr></thead><tbody>{display.map(l=><tr key={l.id}><td>{approachLabel(l.node, l.approach)} · {stopLaneLabel(l.id)}<br/><small title="Mã làn SUMO">{l.id}</small></td><td>{l.served}</td>
    <td>{fmt(l.q)}</td><td>{fmt(l.delay)}</td><td style={{color:colors[l.los??'']}}>{l.los??(l.clear?'Thông thoáng':'—')}</td>
    <td>{note(l)}</td></tr>)}</tbody></table></div>
}

type RoadPeriod = Period & {measured?:Record<string,number|undefined>}
export function useRoadPeriods(id:string|undefined,node:string,time?:number|null) {
  const run=useLaneRun(id)
  const gold=useResearchDataset(id??'', 'directions', {purpose:'OPERATIONAL_60',intersectionId:node},
    !!id && !run && time!=null && time>=60)
  if(run) {
    const minutes=run.windows.filter(w=>w.end-w.start===60)
    return {periods:minutes.length?minutes:[run.all],run}
  }
  const parts=new Map<number,RoadPeriod>()
  if(id && gold.data?.publication.runId===id) for(const row of gold.data.items){
    if(!row.scopeId.startsWith(node+'/') || row.endTime-row.startTime!==60 || row.endTime>(time??0))continue
    const part:RoadPeriod=parts.get(row.startTime)??{start:row.startTime,end:row.endTime,lanes:[],measured:{}}
    part.measured![row.scopeId]=value(row,delay)
    parts.set(row.startTime,part)
  }
  return {periods:[...parts.values()].sort((a,b)=>a.start-b.start),run}
}

function roadStatus(w:RoadPeriod,key:string) {
  const lanes=w.lanes.filter(l=>arm(l)===key)
  const seconds=w.measured ? w.measured[key] : worst(lanes)?.delay
  const letter=grades[grade(seconds??undefined)]
  const title=levels[letter as keyof typeof levels]??'Chưa đủ dữ liệu'
  return {lanes,seconds,letter,title,color:colors[letter]??'#95a7b8'}
}

export function RoadBadge({period,scope}:{period:RoadPeriod;scope:string}) {
  const {letter,title,color}=roadStatus(period,scope)
  return <strong style={{color}}>{letter} · {title}</strong>
}

export function RoadLos({periods,period,scope,select,historical}:{
  periods:RoadPeriod[];period:RoadPeriod;scope:string;select:(key:string)=>void;historical:boolean
}) {
  const [expanded,setExpanded]=useState(false)
  const current=roadStatus(period,scope)
  const latest=period===periods.at(-1)
  return <section className="road-los" aria-label="Diễn biến mức phục vụ">
    <div className="road-los-now">
      <strong style={{color:current.color}}>LOS {current.letter} · {current.title}</strong>
      {current.seconds!=null && <span>Trễ {fmt(current.seconds)} giây/xe</span>}
    </div>
    <div className="road-los-time">{historical?'Lịch sử':latest?'Kỳ cuối đã chốt':'Kỳ đang xem'} · {period.start}–{period.end} s · {period.measured?'Gold':'Ước tính SUMO'}</div>
    <div className="road-los-strip" role="group" aria-label="Chọn khoảng thời gian mô phỏng">
      {periods.map(w=>{
        const {letter,title,color,seconds}=roadStatus(w,scope)
        const label=w.start+'–'+w.end+' s · LOS '+letter+' · '+title+(seconds!=null?' · '+fmt(seconds)+' giây/xe':'')
        return <button key={w.start} type="button" aria-label={label} title={label} aria-pressed={period===w}
          onClick={()=>select(w===periods.at(-1)?'':w.start+'-'+w.end)} style={{color}}>
          <b style={{background:color+'22'}}>{letter}</b>
          <span>{seconds==null?'—':seconds.toLocaleString('vi-VN',{minimumFractionDigits:1,maximumFractionDigits:1})+' s'}</span>
          <small>{w.start}–{w.end}s</small>
        </button>
      })}
    </div>
    {current.lanes.length>0 && <button type="button" className="road-los-more" aria-expanded={expanded}
      onClick={()=>setExpanded(!expanded)}>{expanded?'Ẩn chi tiết':'Chi tiết'} {current.lanes.length} làn</button>}
    {expanded && current.lanes.length>0 && <LaneTable lanes={current.lanes}/>}
  </section>
}

export function LaneHeatmap({run, start, end, warmupEnd = 120, overview}: {
  run: Run
  start?: number
  end?: number
  warmupEnd?: number
  overview: OverviewData
}) {
  const [pinned,setPinned] = useState<string>()
  const from = Math.max(start ?? 0, warmupEnd)
  const minutes = run.windows
    .filter(w => w.end - w.start === 60 && w.start >= from && w.end <= (end ?? run.all.end))
    .sort((a,b) => a.start - b.start)
    .map(w => ({
      ...w,
      lanes: w.lanes.map(lane => {
        const estimate = lane.estimate
        if (estimate?.source === 'expanded' && w.end - estimate.seconds < warmupEnd) {
          return { ...lane, estimate: undefined }
        }
        return lane
      }),
    }))
  const latest = minutes.at(-1)
  if (!latest) return <p className="research-context">Chưa có khoảng LOS23 đủ 60 giây sau khởi động trong khoảng lọc.</p>
  const detail = minutes.find(w => w.start + ':' + w.end === pinned) ?? latest
  return <TrafficOverview {...overview} los={{minutes}}
    selectedWindow={detail.start+':'+detail.end}
    followLatest={pinned ? ()=>setPinned(undefined) : undefined}
    select={(id,window)=>{
      if (window) setPinned(window)
      overview.select(id,window)
    }}/>
}
