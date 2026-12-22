import {LosPriority} from './LosPriority'
import {palette,type LosReport} from '@/utils/operationsLos'
import { approachLabel } from '@/utils/operationsLabels'
import {useMemo,useRef,useState} from 'react'
import {Link} from 'react-router-dom'
import {Pause,Play,RotateCcw} from 'lucide-react'
import type {UseLiveVehicleStreamResult} from '@/hooks/useLiveVehicleStream'
// Junction footprints from Visualize/Visualize/intersection.net.xml, in SUMO metres.
import junctionShapes from '@/data/junctionShapes.json'
import {MapVehicles} from './MapVehicles'
import {useMapPlayback} from './useMapPlayback'
import {getBundledNetwork} from '@/utils/liveNetworkGeometry'
import {TRAFFIC_LOCATIONS} from '@/utils/trafficPresentation'
import {arms,detailLink,readRoads,type Reading} from '@/utils/roadReadings'
import {Panel,PanelHeader} from './OperationalUI'
import {roadInfo,useMapInspector} from './MapInspector'

const lights:Record<string,[string,string]>={green:['#52ec9a','Xanh'],red:['#ff625c','Đỏ'],yellow:['#ffdf57','Vàng']}
const streets=[
  [328,282,43,'Trần Quốc Thảo'],[438,275,-46,'Ngô Thời Nhiệm'],
  [175,298,-46,'Điện Biên Phủ'],[573,263,43,'Lê Quý Đôn'],
  [189,451,43,'Trương Định'],[572,385,-46,'Nguyễn Đình Chiểu'],
] as const

type Stream=Pick<UseLiveVehicleStreamResult,'subscribeFrames'|'frameRef'|'network'|'status'>
export function TrafficMap({live,runId,generation,report}:{live:Stream;report?:LosReport;runId?:string;generation?:number}){
  return <Simulation key={JSON.stringify([runId,generation])} live={live} runId={runId} report={report}/>
}

function Simulation({live,runId,report}:{live:Stream;report?:LosReport;runId?:string}){
  const playback=useMapPlayback(live.frameRef,runId,live.subscribeFrames)
  const {frame,following,playing,start,end,time}=playback
  const network=live.network??getBundledNetwork()
  const [smooth,setSmooth]=useState(false)
  const [selected,setSelected]=useState('')
  const {paths,lanes,nodes,edges,box,known}=useMemo(()=>{
    const nodes=TRAFFIC_LOCATIONS.intersections.map(i=>({...i,point:network.junctions.find(j=>j.id===i.tls)}))
    const edges=new Set(network.edges.map(e=>e.id))
    const known=nodes.every(n=>n.point)&&arms.every(a=>a.sensingEdges.every(id=>edges.has(id)))
    const paths=network.edges.map(e=>({
      key:e.id,arm:known?arms.find(r=>r.sensingEdges.includes(e.id)):undefined,
      d:'M'+e.shape.map(([x,y])=>x+','+(730-y)).join(' L'),
    }))
    const lanes=network.edges.flatMap(e=>(e.lanes?.length?e.lanes:[{id:e.id,width:e.numLanes*3.2,shape:e.shape}])
      .map(l=>({id:l.id,width:l.width||3.2,d:'M'+l.shape.map(([x,y])=>x+','+(730-y)).join(' L')})))
    const {minX,maxX,minY,maxY}=network.bounds
    return {paths,lanes,nodes,edges,known,box:[minX-15,730-maxY-15,maxX-minX+30,maxY-minY+30]}
  },[network])
  const roadSurface=useMemo(()=><>
        {known&&<g transform="translate(0 730) scale(1 -1)" fill="#46596d">
          {Object.entries(junctionShapes).map(([id,points])=><polygon key={id} points={points}/>)}
        </g>}
        {lanes.map(p=><path key={p.id} d={p.d} stroke="#46596d" strokeLinecap="round" strokeWidth={p.width-.12} fill="none"/>)}
  </>,[known,lanes])
  const rows=useMemo<Reading[]>(()=>readRoads(frame,edges),[frame,edges])
  const mapRef=useRef<HTMLDivElement>(null)
  const [located,setLocated]=useState('')
  const overlay=known && (report?.preview ? !frame : (following && report?.end!=null &&
    (!frame || report.end<=frame.simulationTime))) ? report : undefined
  const delayed=playback.stale||live.status!=='connected'
  const mode=!frame?'Chờ SUMO':!following?'Xem lại':delayed?'Khung cuối · mất cập nhật':'SUMO trực tiếp'
  const source=frame?mode+' · '+frame.simulationTime+' s':mode
  const focus=nodes.find(n=>n.id===selected)
  const signals=frame?.trafficLights.find(t=>t.intersectionId===focus?.id)?.colors
  const viewport=focus?.point?[focus.point.x-185,730-focus.point.y-155,370,310]:box
  const inspect=useMapInspector([
    ...rows.map(row=>{
      const rating=overlay?.grades[row.id]
      const info=roadInfo({...row,grade:rating?.grade},detailLink(row),source)
      if(rating&&overlay){
        info.source=overlay.preview?overlay.source:source+' · LOS '+overlay.source
        if(overlay.preview)info.facts=info.facts.filter(f=>f!=='Chưa có số đo').concat(rating.speed+' km/h · '+rating.queue+' m chờ')
      }
      return info
    }),
    ...nodes.map(node=>{
      const approaches=rows.filter(r=>r.intersectionId===node.id)
      const observed=approaches.every(r=>r.count!=null)
      return {id:node.id,title:node.name,subtitle:'Giao lộ '+node.id,source,
        to:'/intersections/'+encodeURIComponent('urn:ngsi-ld:Intersection:'+node.id),
        facts:[approaches.length+' hướng vào',observed?approaches.reduce((sum,r)=>sum+(r.count??0),0)+' xe trong vùng đo':'Chưa đủ số liệu']}
    }),
  ])
  return <>
    {report&&<LosPriority report={report} liveRows={frame&&following&&!delayed?rows:undefined} onLocate={id=>{
      setLocated(id)
      setSelected(arms.find(a=>a.id===id)?.intersectionId??'')
      mapRef.current?.scrollIntoView({block:'center',behavior:'smooth'})
    }}/>}
    <Panel className="traffic-map-panel">
    <PanelHeader title="Mô phỏng giao thông" description="Rê chuột lên đoạn đường để xem số đo. Nhấn vào đoạn đường để mở chi tiết tại giao lộ." actions={<span className="traffic-map-source" data-live={!!frame&&following&&!delayed}>{mode}</span>}/>
    <div className="map-node-picker" role="group" aria-label="Chọn giao lộ">
      <button aria-pressed={!selected} onClick={()=>{setSelected('');setLocated('')}}>Toàn mạng</button>
      {nodes.map(node=><button key={node.id} disabled={!node.point} aria-pressed={selected===node.id} onClick={()=>{setSelected(node.id);setLocated('')}}>{node.id} · {node.name}</button>)}
    </div>
    {overlay&&Object.keys(overlay.grades).length>0&&<div className="map-caption" style={{marginBottom:10}}>
      <span>Màu đường theo LOS · {overlay.source}</span>
      <span>{(['A','B','C','D','E','F'] as const).map(g=><strong key={g} style={{color:palette[g],marginLeft:12}}>{g}</strong>)}</span>
    </div>}
    <div className="map-stage" ref={mapRef}>
      <svg viewBox={viewport.join(' ')} aria-label="Bản đồ 5 giao lộ và 17 hướng đo">
        {roadSurface}
        {paths.map(({arm,key,d})=>{
          if(!arm)return null
          const row=rows.find(r=>r.id===arm.id)!
          const grade=overlay?.grades[row.id]?.grade
          return <Link key={key} to={detailLink(row)} {...inspect.bind(row.id)}>
            <path d={d} className="map-hit"/>
            {(inspect.activeId===row.id||located===row.id)&&<path d={d} className="map-trace" stroke="#b3efff" strokeOpacity=".42" strokeWidth="10" fill="none"/>}
            <path d={d} className="map-trace" stroke={grade?palette[grade]:"#57c1e4"} strokeOpacity={grade ? .88 : .38} strokeWidth={grade?5:3} fill="none"/>
          </Link>
        })}
        <MapVehicles network={network} viewport={viewport} frame={frame}
          previous={smooth?playback.previous:undefined} intervalMs={playback.intervalMs} next={smooth?playback.next:undefined} fraction={playback.fraction}/>
        {known&&<g className="road-names" aria-hidden="true" style={focus?{fontSize:11}:undefined}>{streets.filter(([, , ,name])=>!focus||focus.name.includes(name)).map(([x,y,angle,name])=>
          <text key={name} transform={'translate('+x+' '+y+') rotate('+angle+')'}>{name}</text>)}</g>}
        {nodes.map(({id,point:p})=>p&&<Link key={id} {...inspect.bind(id)} to={'/intersections/'+encodeURIComponent('urn:ngsi-ld:Intersection:'+id)}>
          <circle cx={p.x+(focus?23:34)} cy={730-p.y} r={focus?8:13} stroke={id===selected?'white':'#81cfe6'} strokeWidth="2" fill="#0b1927"/>
          <text x={p.x+(focus?23:34)} y={730-p.y} fill="white" fontSize={focus?11:18} textAnchor="middle" dy=".35em">{id}</text>
        </Link>)}
      </svg>
      {inspect.inspector}
    </div>
    <div className="map-player">
      <button disabled={!frame} onClick={playback.toggle}>
        {playing||following?<Pause size={15}/>:<Play size={15}/>}{playing||following?'Tạm dừng':time>=end?'Phát lại':'Phát'}
      </button>
      <input type="range" aria-label="Thời gian mô phỏng" min={start} max={end} step="any" value={time}
        disabled={end<=start} onChange={e=>playback.seek(e.currentTarget.valueAsNumber)}/>
      <output>{!frame?'—':time.toFixed(1)+' s'}</output>
      {!following&&<button onClick={playback.resume}><RotateCcw size={14}/>Về trực tiếp</button>}
    </div>
    <div className="map-caption">
      <span>{frame?frame.vehicles.length+' xe toàn mạng · '+source:'Chưa nhận được khung xe của lượt mô phỏng.'}</span>
      <label title="Nội suy giữa hai khung liên tiếp của cùng xe. Bỏ chọn để xem đúng từng khung SUMO gửi.">
        <input type="checkbox" checked={smooth} onChange={e=>setSmooth(e.target.checked)}/> Làm mượt chuyển động
      </label>
      <span><b>Xe chạy</b> · <em>Xe dừng</em></span>
    </div>
    {focus&&<div className="map-focus">{rows.filter(r=>r.intersectionId===focus.id).map(r=>{
      const signal=lights[signals?.[r.key]??'']
      return <Link key={r.id} to={detailLink(r)}>
        {signal&&<span style={{color:signal[0]}}>● {signal[1]} · </span>}
        {approachLabel(r.intersectionId, r.key)} · {r.street} · {r.direction} · {r.count??'—'} xe
      </Link>
    })}</div>}
    </Panel>
  </>
}
