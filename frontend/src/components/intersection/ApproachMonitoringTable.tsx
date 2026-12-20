import {useEffect,useRef} from 'react'
import {Link,useSearchParams} from 'react-router-dom'
import {arms,laneDensity,type Reading} from '@/utils/roadReadings'
import {numberVi as fmt} from '@/utils/trafficPresentation'
import {RoadFocus} from './RoadFocus'
import type { ApproachRow } from '@/utils/intersectionDetail'
import { finiteNumber } from '@/utils/intersectionDetail'
import { DetailSection, DetailValue, SignalState } from './DetailPrimitives'

export function ApproachMonitoringTable({node,rows,loading,time}:{
  node:string; rows:ApproachRow[]; loading:boolean; time?:number|null
}){
  const [params]=useSearchParams()
  const panel=useRef<HTMLDivElement>(null)
  const fromMap=params.get('from')==='operations'
  useEffect(()=>{
    if(fromMap)panel.current?.scrollIntoView?.({block:'start'})
  },[fromMap,node])
  const monitored=arms.filter(a=>a.intersectionId===node)
  const roads:Reading[]=monitored.map(arm=>{
    const sensor=rows.find(row=>row.direction===arm.key)?.sensor
    const count=sensor?.vehicleCount
    const speed=sensor?.averageSpeed
    return {...arm,count:finiteNumber(count)&&count>=0?count:undefined,
      speed:count!==0&&finiteNumber(speed)&&speed>=0?speed:undefined}
  })
  const selected=roads.find(r=>r.id===params.get('road'))??roads[0]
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
  const source=loading?'Đang tải số đo…':finiteNumber(time)?'Orion · thời điểm mô phỏng '+fmt(time,2)+' s':'Chưa có thời điểm quan sát'
  return <div ref={panel} style={{scrollMarginTop:80,minWidth:0}}><DetailSection className="road-monitor" title="Vận tốc và mật độ theo đoạn đường"
    description="Chọn một đoạn trên bản đồ hoặc tên đường trong bảng. Màu xanh sáng đánh dấu hướng vào đang chọn."
    action={<span className="id-caption">{source}</span>}>
    {selected&&<RoadFocus roads={roads} selected={selected} link={link} source={source}/>}
    {!entries.length?<p className="id-empty">{loading?'Đang tải…':'Chưa có dữ liệu hướng vào.'}</p>:
    <table className="id-approach-table">
      <caption className="sr-only">Số đo theo từng hướng vào giao lộ</caption>
      <thead><tr><th scope="col">Đoạn đường · hướng vào</th>
        <th scope="col">Vận tốc TB<small>km/h</small></th><th scope="col">Mật độ<small>xe/km/làn</small></th>
        <th scope="col">Số xe<small>xe</small></th><th scope="col">Lưu lượng đến<small>PCU/h</small></th>
        <th scope="col">Hàng chờ<small>m</small></th><th scope="col">Xe chờ<small>xe</small></th><th scope="col">Đèn</th>
      </tr></thead>
      <tbody>{entries.map(({row,road})=>{
        const sensor=row?.sensor
        const active=!!road&&selected?.id===road.id
        return <tr key={road?.id??row?.id} data-selected={active}>
          <th scope="row">{road?<Link to={link(road.id)} replace preventScrollReset aria-current={active?'true':undefined}>
            <strong>{road.street}</strong><small>{road.direction}</small>
          </Link>:row?.direction}</th>
          <td data-label="Vận tốc TB (km/h)">{fmt(road?road.speed:sensor?.averageSpeed,1)}</td>
          <td data-label="Mật độ (xe/km/làn)">{road?fmt(laneDensity(road,road.count),1):'—'}</td>
          <td data-label="Số xe"><DetailValue value={sensor?.vehicleCount}/></td>
          <td data-label="Lưu lượng đến (PCU/h)"><DetailValue value={finiteNumber(sensor?.arrivalRatePcuPerSec)?sensor.arrivalRatePcuPerSec*3600:null}/></td>
          <td data-label="Hàng chờ (m)"><DetailValue value={sensor?.queueLength} decimals={1}/></td>
          <td data-label="Xe chờ"><DetailValue value={sensor?.waitingVehicleCount}/></td>
          <td data-label="Đèn"><div className="id-signal-list">{row?.signals.length
            ?row.signals.map((light,i)=><SignalState key={light.id??i} status={light.currentStatus}/>)
            :<SignalState status={null}/>}</div></td>
        </tr>
      })}</tbody>
    </table>}
    <p className="id-footnote">Mật độ = số xe trên đoạn đo ÷ tổng chiều dài các làn (km). Không có xe thì mật độ bằng 0 và vận tốc không xác định. Dấu — nghĩa là chưa có số đo hoặc không áp dụng. Đèn hiển thị theo hướng vào, không theo từng hướng rẽ.</p>
  </DetailSection></div>
}
