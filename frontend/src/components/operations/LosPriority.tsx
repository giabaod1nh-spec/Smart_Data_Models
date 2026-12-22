import { approachLabel, stopLaneLabel } from '@/utils/operationsLabels'
import {useState} from 'react'
import {Link} from 'react-router-dom'
import {ArrowUpRight} from 'lucide-react'
import {arms,detailLink,levels,type Grade,type Reading} from '@/utils/roadReadings'
import {advice,palette,type LosReport} from '@/utils/operationsLos'
import {numberVi as fmt} from '@/utils/trafficPresentation'
import {Panel, PanelHeader} from './OperationalUI'
import '@/styles/los-priority.css'

const filters=['F','E','D','C','AB'] as const

export function LosPriority({report,onLocate,liveRows}:{report:LosReport;onLocate:(id:string)=>void;liveRows?:Reading[]}){
  const [filter,setFilter]=useState('')
  const [choice,setChoice]=useState('')
  const ranked=arms.flatMap(road=>{
    const assessment=report.grades[road.id]
    return assessment?[{...road,...assessment}]:[]
  }).sort((a,b)=>b.grade.localeCompare(a.grade)||(b.minutes??0)-(a.minutes??0))
  const visible=ranked.filter(r=>!filter||filter.includes(r.grade))
  const current=visible.find(r=>r.id===choice)??visible[0]
  const urgent=ranked.filter(r=>'EF'.includes(r.grade)).length
  const stopped=liveRows?.filter(r=>r.stopped!=null&&r.stopped>0).sort((a,b)=>b.stopped!-a.stopped!)[0]
  return <Panel className="los-panel" ariaLabel="Ưu tiên theo LOS">
    <PanelHeader title="Mức phục vụ theo hướng vào" description={report.preview?'Dữ liệu mẫu · 07:30 · LOS minh họa độc lập với xe SUMO':report.source}
      actions={<span className="los-total">{ranked.length?urgent+' hướng cần kiểm tra · '+ranked.length+'/'+arms.length+' có LOS':'Chưa có LOS'}</span>}/>
    {!ranked.length?<p className="los-note">Chờ kết quả đủ các làn tại vạch dừng. Trong lúc chờ, xem số xe dừng và vận tốc trên bản đồ để kiểm tra từng hướng.</p>:<>
      <div className="los-filters" role="group" aria-label="Lọc mức phục vụ">
        <button aria-pressed={!filter} onClick={()=>setFilter('')}>Tất cả <b>{ranked.length}</b></button>
        {filters.map(key=>{
          const grade=key[0] as Grade
          const count=ranked.filter(r=>key.includes(r.grade)).length
          return <button key={key} disabled={!count} aria-pressed={filter===key} onClick={()=>setFilter(filter===key?'':key)}>
            <strong style={{color:palette[grade]}}>{key==='AB'?'A–B':key}</strong> {levels[grade]} <b>{count}</b>
          </button>
        })}
      </div>
      {current?<div className="los-body">
        <div className="los-list" key={filter} aria-label="Các hướng theo thứ tự ưu tiên">
          {visible.map(r=><button key={r.id} aria-pressed={r.id===current.id} onClick={()=>setChoice(r.id)}>
            <strong style={{color:palette[r.grade]}}>LOS {r.grade}</strong>
            <span>{r.street}<small>{approachLabel(r.intersectionId, r.key)} · {r.direction}</small></span>
            <small>{r.minutes!=null?r.minutes+' phút':'Giao lộ '+r.intersectionId}</small>
          </button>)}
        </div>
        <div className="los-action" aria-live="polite">
          <div><strong style={{color:palette[current.grade]}}>LOS {current.grade} · {levels[current.grade]}</strong> · {approachLabel(current.intersectionId, current.key)}</div>
          <h3>{current.street}</h3><small>{current.direction}</small>
          {current.queue!=null?<p>{current.speed} km/h · Hàng chờ {current.queue} / {fmt(current.length,2)} m · {current.residual}/5 chu kỳ còn xe cuối xanh</p>:
            <p>Làn có LOS xấu nhất tại vạch dừng · <span title={current.lane}>{stopLaneLabel(current.lane)}</span> (đếm từ phải theo chiều xe chạy)</p>}
          <p><b>Đề xuất</b> · {advice[current.grade]}</p>
          <div className="los-links">
            <button onClick={()=>onLocate(current.id)}>Định vị trên bản đồ</button>
            <Link to={detailLink(current)}>Xem giao lộ <ArrowUpRight size={14}/></Link>
          </div>
        </div>
      </div>:<p className="los-note">Không còn hướng nào ở mức đã chọn. Chọn Tất cả để xem các hướng còn lại.</p>}
      <p className="los-note">A tốt nhất, F kém nhất. Ưu tiên E–F, theo dõi D. {report.preview?'LOS và đề xuất minh họa, không điều khiển đèn.':'Mỗi hướng hiển thị LOS xấu nhất trong các làn tại vạch dừng của kỳ đã công bố. Kiểm tra lại hiện trạng trước khi xử lý.'}</p>
    </>}
    {stopped&&(report.preview||!ranked.length)&&<p className="los-live">
      <b>SUMO trực tiếp · Nhiều xe dừng nhất</b> <Link to={detailLink(stopped)}>{approachLabel(stopped.intersectionId, stopped.key)} · {stopped.street} · {stopped.direction}</Link>
      {' · '}{stopped.stopped}/{stopped.count} xe dừng · {fmt(stopped.speed,1)} km/h. Kiểm tra sau pha xanh để phân biệt xe chờ đèn với ùn kéo dài.
    </p>}
  </Panel>
}

