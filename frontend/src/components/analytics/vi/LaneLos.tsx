import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { httpClient } from '@/api/httpClient'
import { Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { arms } from '@/utils/roadReadings'
import './laneLos.css'

type Grade = { los: string | null; delay: number | null; reasons: string[]; floor: boolean; fit: boolean; g14: boolean }
type Lane = Grade & { id: string; node: string; approach: string; served: number; q: number | null; capacity?: number | null }
type Period = { start: number; end: number; lanes: Lane[] }
type Snapshot = {
  schema: string; seconds: number; demand: { simulation_run_id?: string }; windows?: Period[]
  lanes: (Lane & { stages: { report: Grade } })[]
}
type Run = { id: string; all: Period; windows: Period[] }
const colors: Record<string,string> = {A:'#46d8a1', B:'#97d974', C:'#f3d467', D:'#ffa954', E:'#fc7373', F:'#df83bf'}
const directions: Record<string,string> = {North:'Bắc',South:'Nam',East:'Đông',West:'Tây'}
const reasons: Record<string,string> = {
  NO_DEMAND:'Không có nhu cầu ròng', INITIAL_QUEUE:'Hàng chờ tồn đầu kỳ',
  UNRESOLVED_TRANSFER:'Chuyển làn chưa cân bằng', DIFFERENT_SERVICE_WINDOWS:'Khác khoảng xanh',
  F32_OPPOSING_FLOW:'Thiếu số đo dòng đối diện', F5_OUTSIDE_DOMAIN:'Ngoài miền tính trễ F.5',
  TANGENT_INSCRIBED_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN:'Ngoài miền Hình 38',
}
const fmt = (v?: number|null) => v == null ? '—' : v.toLocaleString('vi-VN',{maximumFractionDigits:2})
const span = (w: Period) => w.start+'–'+w.end+' s'
const arm = (l: Lane) => l.node+'/'+l.approach
const street = (l: Lane) => arms.find(a => a.intersectionId===l.node && a.key===l.approach)?.street
const road = (l: Lane) => l.node+' · '+(directions[l.approach] ?? l.approach)+' · '+(street(l) ?? l.approach)

export function useLaneRun(id?: string) {
  const query = useQuery<Run|null>({queryKey:['los23',id],enabled:!!id,retry:false,staleTime:10000,
    refetchInterval: q => q.state.data?.windows.length ? false : 15000,
    queryFn:async ({signal}):Promise<Run|null> => {
      const {data} = await httpClient.get<{data:{snapshot:Snapshot}[]}>('/api/analytics/los23',{params:{runId:id},signal})
      const s = data.data.find(r => r.snapshot.demand.simulation_run_id===id)?.snapshot
      if (!id || !s || s.schema!=='los23.v1' || s.lanes.length!==23) return null
      const all = {start:0,end:s.seconds,lanes:s.lanes.map(l => ({...l,...l.stages.report}))}
      return {id,all,windows:s.windows ?? []}
    }})
  return query.data
}

export function worst(lanes: Lane[]) {
  if (!lanes.length || lanes.some(l=>!l.los || l.delay==null)) return undefined
  return lanes.reduce((a,b)=>a.delay! >= b.delay! ? a : b)
}

function note(l: Lane) {
  if (!l.los) return l.reasons.map(k=>reasons[k] ?? k).join(' · ') || 'Chưa đủ dữ liệu'
  return [l.fit && 'Kasa',l.floor && 'Ngưỡng 8 m',l.g14 && 'G.14'].filter(Boolean).join(' · ') || 'Nghiêm ngặt'
}

function LaneTable({lanes}:{lanes:Lane[]}) {
  return <div className="lane-scroll"><table><thead><tr>
    {['Làn SUMO','Qua vạch','q (PCU/h)','Trễ (s/xe)','LOS','Cơ sở tính'].map(h=><th key={h}>{h}</th>)}
  </tr></thead><tbody>{lanes.map(l=><tr key={l.id}><td>{l.id}</td><td>{l.served}</td>
    <td>{fmt(l.q)}</td><td>{fmt(l.delay)}</td><td style={{color:colors[l.los??'']}}>{l.los??'—'}</td>
    <td>{note(l)}</td></tr>)}</tbody></table></div>
}

export function RoadLos({period,lanes}:{period:Period;lanes:Lane[]}) {
  const grade = worst(lanes)
  return <section className="lane-los">
    <strong>LOS hướng vào · {grade?.los ?? '—'} · {span(period)}</strong>
    <p>{lanes.filter(l=>l.los).length}/{lanes.length} làn có kết quả · Ước tính sau khi kết thúc lượt. Chỉ xếp hướng khi đủ các làn.</p>
    <LaneTable lanes={lanes}/>
  </section>
}

export function LaneHeatmap({run,start,end}:{run:Run;start?:number;end?:number}) {
  const [width,setWidth] = useState(60)
  const [byLane,setByLane] = useState(false)
  const [focus,setFocus] = useState<{key:string;start:number}>()
  const windows = run.windows.filter(w=>w.end-w.start===width && w.start>=(start??0) && w.end<=(end??run.all.end))
  const keyOf = (l:Lane)=>byLane?l.id:arm(l)
  const groups = [...new Set(run.all.lanes.map(keyOf))]
  const group = focus?.key ?? groups[0]
  const selected = windows.find(w=>w.start===focus?.start) ?? windows.at(-1)
  const sample = run.all.lanes.find(l=>keyOf(l)===group)
  const detail = focus?.start===-1 ? run.all : selected ?? run.all
  const total = run.all.lanes.filter(l=>l.los).length
  return <Panel><div className="lane-los">
    <PanelHeader title="Mức phục vụ theo thời gian" description={`FIXED mixed · Ước tính từ SUMO · Toàn lượt ${span(run.all)} có ${total}/23 làn được xếp LOS. Các ô tính riêng từng khoảng, gồm cả khởi động.`}/>
    <div className="lane-tools">
      {['Hướng vào','Từng làn'].map((t,i)=><button key={t} aria-pressed={byLane===!!i} onClick={()=>{setByLane(!!i);setFocus(undefined)}}>{t}</button>)}
      {[60,300].map(n=><button key={n} aria-pressed={width===n} disabled={!run.windows.some(w=>w.end-w.start===n)}
        onClick={()=>{setWidth(n);setFocus(undefined)}}>{n===60?'1 phút':'5 phút trượt'}</button>)}
      <span>Trễ trung bình (s/xe)</span>
      {Object.entries(colors).map(([g,c],i)=><b key={g} style={{color:c}}>{g} {['≤20','≤35','≤50','≤70','≤100','>100'][i]}</b>)}
    </div>
    {windows.length ? <div className="lane-scroll"><table className="lane-grid"><thead><tr>
      <th>{byLane?'Làn / hướng':'Đường / hướng vào'}</th>{windows.map(w=><th key={w.start}>{span(w)}</th>)}
      <th>Toàn lượt</th></tr></thead><tbody>
      {groups.map(key=>{
        const l = run.all.lanes.find(x=>keyOf(x)===key)!
        const title = byLane ? road(l)+' · '+l.id : road(l)
        return <tr key={key}><th>{title}</th>{[...windows,run.all].map(w=>{
          const lanes = w.lanes.filter(x=>keyOf(x)===key)
          const critical = worst(lanes)
          const color = colors[critical?.los??''] ?? '#94a3b8'
          const hint = title+' · '+span(w)+' · '+(critical ? critical.los+' · '+fmt(critical.delay)+' s/xe' : lanes.filter(x=>!x.los).map(note).join(', '))
          return <td key={w===run.all?'all':w.start}><button title={hint} aria-label={hint}
            aria-pressed={key===group && w===detail} style={{color,background:color+'22'}}
            onClick={()=>setFocus({key,start:w===run.all?-1:w.start})}>{critical?.los??'—'}</button></td>
        })}</tr>
      })}
    </tbody></table></div> : <p>Không có kỳ trọn vẹn trong khoảng lọc. Bảng dưới hiển thị toàn lượt.</p>}
    <p>Chọn ô để xem các làn. Hướng lấy mức trễ cao nhất khi đủ tất cả làn. Dấu — cho biết thiếu dữ liệu. Phần Gold bên dưới giữ phạm vi và trạng thái công bố gốc.</p>
    {sample && <><strong>{road(sample)} · {span(detail)}</strong>
      <Link className="lane-link" to={'/intersections/'+encodeURIComponent('urn:ngsi-ld:Intersection:'+sample.node)+'?'+new URLSearchParams({
        road:sample.node+'-'+sample.approach,losRun:run.id,losPeriod:detail===run.all?'':detail.start+'-'+detail.end,
      })}>Xem đoạn đường tại giao lộ {sample.node} →</Link>
      <LaneTable lanes={detail.lanes.filter(l=>arm(l)===arm(sample))}/></>}
  </div></Panel>
}
