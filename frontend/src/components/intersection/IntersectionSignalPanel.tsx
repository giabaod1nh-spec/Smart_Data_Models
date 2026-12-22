import { approachLabel } from '@/utils/operationsLabels'
import {Link,useSearchParams} from 'react-router-dom'
import {DetailSection} from './DetailPrimitives'
import {arms} from '@/utils/roadReadings'
import {approachLights} from '@/utils/approachSignals'
import {finiteNumber,type ApproachRow} from '@/utils/intersectionDetail'
import {numberVi as fmt} from '@/utils/trafficPresentation'
import type {TrafficLightResponse} from '@/types/realtime'

// Program 0 in Visualize/Visualize/intersection.net.xml. All links on each
// approach have the same green and red totals. Red includes the opposing yellow.
const reference:Record<string,readonly [number,number,number]>={
  A:[39,6,45], B:[40,5,45], C:[40,5,45], D:[40,5,45], M:[40,5,45],
}
const columns=[
  ['greenDurationCurrent','Xanh','green'],
  ['yellowDuration','Vàng','yellow'],
  ['redDurationCurrent','Đỏ','red'],
] as const

function seconds(values:(number|null)[]){
  const value=values[0]
  if(!finiteNumber(value)||value<0||values.some(v=>v!==value))return '—'
  return fmt(value,2)+' s'
}

export function IntersectionSignalPanel({node,rows,lights,time,preview,stale}:{
  node:string;rows:ApproachRow[];lights:TrafficLightResponse[];time?:number|null;preview:boolean;stale:boolean
}){
  const [params]=useSearchParams()
  const roads=arms.filter(a=>a.intersectionId===node)
  const selected=roads.find(r=>r.id===params.get('road'))??roads[0]
  const plan=preview?reference[node]:undefined
  const source=plan?'SUMO · phương án cố định tham khảo':finiteNumber(time)
    ?'Orion · '+fmt(time,2)+' s mô phỏng'+(stale?' · lần ghi nhận cuối':''):'Đang chờ dữ liệu Orion'

  return <DetailSection title="Thời lượng đèn theo hướng vào" className="signal-timing"
    description="Thời lượng mỗi màu tính bằng giây. Chọn tên đường để xem hướng vào trên bản đồ."
    action={<span className="id-caption">{source}</span>}>
    <table>
      <thead><tr><th scope="col">Đoạn đường</th>
        {columns.map(([key,label,tone])=><th key={key} scope="col" className={'timing-'+tone}>{label}</th>)}
      </tr></thead>
      <tbody>{roads.map(road=>{
        const matching=approachLights(road.key,rows.find(r=>r.direction===road.key),lights)
        const next=new URLSearchParams(params)
        next.set('road',road.id)
        const active=selected?.id===road.id
        return <tr key={road.id} data-selected={active}>
          <th scope="row"><Link to={'?'+next.toString()} replace preventScrollReset aria-current={active?'true':undefined}>
            {road.street}<small>{approachLabel(node, road.key)}</small><small>{road.direction}</small>
          </Link></th>
          {columns.map(([key,,tone],i)=><td key={key} className={'timing-'+tone}>
            {seconds(plan?[plan[i]]:matching.map(l=>l[key]))}
          </td>)}
        </tr>
      })}</tbody>
    </table>
    {!roads.length&&<p className="id-empty">Chưa có thông tin hướng vào.</p>}
    <p className="id-footnote">{plan
      ?'Chương trình 0 của mạng SUMO, chu kỳ 90 giây. Thời lượng thực tế có thể thay đổi khi điều khiển thích ứng.'
      :'Thời lượng cấu hình do Orion báo có thể dùng chung cho cả nút. Dấu — khi thiếu số liệu hoặc các đèn cùng hướng có thời lượng khác nhau.'} Các giá trị này không phải thời gian đếm ngược.</p>
  </DetailSection>
}
