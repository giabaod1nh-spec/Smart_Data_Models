import {RoadLos,useLaneRun,worst} from '@/components/analytics/vi/LaneLos'
import {RoadMetrics} from './RoadMetrics'
import {movingCount,previewReading} from '@/utils/roadMetrics'
import type {LiveFrame} from '@/types/liveTraffic'
import {useEffect,useRef,useState} from 'react'
import {Link,useSearchParams} from 'react-router-dom'
import type {TrafficLightResponse} from '@/types/realtime'
import {approachSignal,reportedSignal,type SignalRoad} from '@/utils/approachSignals'
import {arms,laneDensity} from '@/utils/roadReadings'
import {numberVi as fmt} from '@/utils/trafficPresentation'
import {RoadFocus} from './RoadFocus'
import type { ApproachRow } from '@/utils/intersectionDetail'
import { finiteNumber } from '@/utils/intersectionDetail'
import { DetailSection, DetailValue } from './DetailPrimitives'

export function ApproachMonitoringTable({node,rows,loading,time,run,previewFrame,lights=[],previewColors,stale=false}:{
  node:string; run?:string; previewFrame?:LiveFrame|null; rows:ApproachRow[]; loading:boolean; time?:number|null; lights?:TrafficLightResponse[]; previewColors?:Record<string,string>; stale?:boolean
}){
  const [params]=useSearchParams()
  const historical=params.get('losRun')
  const los=useLaneRun(previewFrame ? undefined : historical || run)
  const [interval,setIntervalKey]=useState(params.get('losPeriod')??'')
  useEffect(()=>setIntervalKey(params.get('losPeriod')??''),[params,run])
  const period=los?.windows.find(w=>w.start+'-'+w.end===interval)??los?.all
  const lanesFor=(key?:string)=>period?.lanes.filter(l=>l.node===node&&l.approach===key)??[]
  const panel=useRef<HTMLDivElement>(null)
  const fromMap=params.get('from')==='operations'||!!historical
  useEffect(()=>{
    if(fromMap)panel.current?.scrollIntoView?.({block:'start'})
  },[fromMap,node])
  const monitored=arms.filter(a=>a.intersectionId===node)
  const roads:SignalRoad[]=monitored.map(arm=>{
    const row=rows.find(r=>r.direction===arm.key)
    const sensor=row?.sensor
    const signal=previewColors?approachSignal([previewColors[arm.key]]):reportedSignal(arm.key,row,lights)
    if(previewFrame)return {...arm,signal,...previewReading(previewFrame,arm)}
    const count=finiteNumber(sensor?.vehicleCount)&&Number.isInteger(sensor.vehicleCount)&&sensor.vehicleCount>=0?sensor.vehicleCount:undefined
    const waiting=sensor?.waitingVehicleCount
    const stopped=finiteNumber(waiting)&&Number.isInteger(waiting)&&waiting>=0&&(count==null||waiting<=count)?waiting:undefined
    const speed=sensor?.averageSpeed
    return {...arm,signal,count,stopped,
      speed:count!==0&&movingCount(count,stopped)!==0&&finiteNumber(speed)&&speed>=0?speed:undefined}
  })
  const selected=roads.find(r=>r.id===params.get('road'))??roads[0]
  const queue=rows.find(r=>r.direction===selected?.key)?.sensor?.queueLength
  function link(id:string){
    const next=new URLSearchParams(params)
    next.set('road',id)
    return '?'+next.toString()
  }
  const extra=rows.filter(row=>!roads.some(road=>road.key===row.direction))
  const entries=[
    ...roads.map(road=>({road,row:rows.find(r=>r.direction===road.key)})),
    ...extra.map(row=>({road:undefined,row})),
  ]
  const source=loading?'Đang tải số đo…':finiteNumber(time)?
    (previewFrame?'TraCI · xe và đèn':previewColors?'TraCI · chỉ tín hiệu đèn':'Orion')+' · '+fmt(time,2)+' s mô phỏng'+(stale?' · Lần ghi nhận cuối':'')
    :'Chưa có thời điểm quan sát'
  return <div ref={panel} style={{scrollMarginTop:80,minWidth:0}}><DetailSection className="road-monitor" title="Đèn tín hiệu, vận tốc và mật độ theo đoạn đường"
    description="Chọn một đoạn trên bản đồ hoặc tên đường trong bảng. Nét xanh sáng là hướng đang chọn. Chấm tròn là đèn của từng hướng."
    action={<span className="id-caption">{source}</span>}>
    {selected&&<RoadFocus roads={roads} selected={selected} link={link} source={source} stale={stale&&finiteNumber(time)}/>}
    {selected&&<RoadMetrics road={selected} queue={finiteNumber(queue)&&queue>=0?queue:undefined} run={run} time={time}/>}
    {historical&&<p className="id-partial-note">LOS theo lượt đã chọn · {historical}. Các cảm biến và đèn bên trên thuộc lượt vận hành hiện tại.
      <Link className="lane-link" to={'/analytics?run='+encodeURIComponent(historical)}>Quay lại Analytics</Link>
      {!los&&' · Chưa có số liệu LOS của lượt này.'}</p>}
    {los&&<label className="lane-period">Kỳ đo LOS
      <select value={period===los.all?'':interval} onChange={e=>setIntervalKey(e.target.value)}>
        <option value="">Toàn lượt · 0–{los.all.end} s</option>
        {los.windows.map(w=><option key={w.start+'-'+w.end} value={w.start+'-'+w.end}>{w.start}–{w.end} s · {(w.end-w.start)/60} phút</option>)}
      </select>
    </label>}
    {period&&selected&&lanesFor(selected.key).length>0&&<RoadLos period={period} lanes={lanesFor(selected.key)}/>}
    {!entries.length?<p className="id-empty">{loading?'Đang tải…':'Chưa có dữ liệu hướng vào.'}</p>:
    <table className="id-approach-table">
      <caption className="sr-only">Số đo theo từng hướng vào giao lộ</caption>
      <thead><tr><th scope="col">Đoạn đường · hướng vào</th>
        <th scope="col">Vận tốc xe chạy<small>km/h</small></th><th scope="col">Mật độ<small>xe/km/làn</small></th>
        <th scope="col">Số xe<small>xe</small></th><th scope="col">Lưu lượng đến<small>PCU/h</small></th>
        <th scope="col">Hàng chờ<small>m</small></th><th scope="col">Xe dừng<small>xe</small></th>{period&&!historical&&<th scope="col">LOS<small>{period.start}–{period.end} s</small></th>}<th scope="col">Đèn</th>
      </tr></thead>
      <tbody>{entries.map(({row,road})=>{
        const sensor=row?.sensor
        const signal=road?.signal??approachSignal(row?.signals.map(l=>l.currentStatus)??[])
        const active=!!road&&selected?.id===road.id
        return <tr key={road?.id??row?.id} data-selected={active}>
          <th scope="row">{road?<Link to={link(road.id)} replace preventScrollReset aria-current={active?'true':undefined}>
            <strong>{road.street}</strong><small>{road.direction}</small>
          </Link>:row?.direction}</th>
          <td data-label="Vận tốc xe chạy (km/h)">{fmt(road?road.speed:sensor?.averageSpeed,1)}</td>
          <td data-label="Mật độ (xe/km/làn)">{road?fmt(laneDensity(road,road.count),1):'—'}</td>
          <td data-label="Số xe"><DetailValue value={road?road.count:sensor?.vehicleCount}/></td>
          <td data-label="Lưu lượng đến (PCU/h)"><DetailValue value={finiteNumber(sensor?.arrivalRatePcuPerSec)?sensor.arrivalRatePcuPerSec*3600:null}/></td>
          <td data-label="Hàng chờ (m)"><DetailValue value={sensor?.queueLength} decimals={1}/></td>
          <td data-label="Xe dừng"><DetailValue value={road?road.stopped:sensor?.waitingVehicleCount}/></td>
          {period&&!historical&&<td data-label="LOS">{worst(lanesFor(road?.key))?.los??'—'}</td>}
          <td data-label="Đèn"><span className="approach-light" style={{color:signal.color}}>
            <i aria-hidden="true"/>{signal.label}
          </span></td>
        </tr>
      })}</tbody>
    </table>}
    <p className="id-footnote">Mật độ = số xe trên đoạn đo ÷ tổng chiều dài các làn (km). Không có xe thì mật độ bằng 0 và vận tốc không xác định. Dấu — nghĩa là chưa có số đo hoặc không áp dụng. Đèn hiển thị theo hướng vào, không theo từng hướng rẽ.</p>
  </DetailSection></div>
}
