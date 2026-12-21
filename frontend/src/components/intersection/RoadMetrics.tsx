import {useResearchDataset} from '@/api/researchApi'
import type {Reading} from '@/utils/roadReadings'
import {FREE_REFERENCE,flowWindow,roadMetrics} from '@/utils/roadMetrics'
import {numberVi as fmt} from '@/utils/trafficPresentation'
import '@/styles/road-metrics.css'

function Pair({label,value,unit}:{label:string;value?:number;unit:string}){
  return <div><dt>{label}</dt><dd>{fmt(value,1)}{value!=null&&<small> {unit}</small>}</dd></div>
}

function Counts({entered,served}:{entered?:number;served?:number}){
  return <dl>
    <Pair label="Vào vùng đo" value={entered} unit="xe"/>
    <Pair label="Qua vạch dừng" value={served} unit="xe"/>
  </dl>
}

function PublishedFlow({road,run,time}:{road:Reading;run:string;time?:number|null}){
  const result=useResearchDataset(run,'directions',{purpose:'OPERATIONAL_300',intersectionId:road.intersectionId},
    time!=null&&time>=300)
  const window=flowWindow(result.data,run,road,time)
  return <>
    <Counts entered={window?.entered} served={window?.served}/>
    <p>{window?'Gold · '+fmt(window.start,2)+'–'+fmt(window.end,2)+' s mô phỏng':
      result.isError?'Không tải được kỳ 5 phút.':result.isLoading?'Đang tải số liệu…':'Chưa có kỳ 5 phút đủ dữ liệu.'}</p>
  </>
}

export function RoadMetrics({road,queue,run,time}:{road:Reading;queue?:number;run?:string;time?:number|null}){
  const {moving,share,travel,freeTravel}=roadMetrics(road,queue)
  return <div className="road-metrics" role="region" aria-label={'Chi tiết vùng đo · '+road.street}>
    <div className="rm-grid">
      <section>
        <h4>Phương tiện · {fmt(road.count)} xe</h4>
        <dl>
          <Pair label="Đang dừng" value={road.stopped} unit="xe"/>
          <Pair label="Đang chạy" value={moving} unit="xe"/>
        </dl>
        {moving!=null&&road.count!=null&&road.count>0?
          <div className="rm-bar" aria-hidden="true"><span style={{width:100*(road.stopped??0)/road.count+'%'}}/></div>:
          <p>{road.count===0?'Vùng đo trống.':'Chưa đủ số liệu phân loại xe.'}</p>}
      </section>
      <section>
        <h4>Hàng chờ dài nhất</h4>
        <dl>
          <Pair label="Chiều dài" value={queue} unit="m"/>
          <Pair label="So với vùng đo" value={share} unit="%"/>
        </dl>
        {share==null?<p>Chưa có chiều dài hàng chờ.</p>:
          <><div className="rm-bar rm-queue" aria-hidden="true"><span style={{width:Math.min(100,share)+'%'}}/></div>
          {share>100&&<p>Vượt chiều dài vùng đo. Cần kiểm tra phạm vi đo.</p>}</>}
      </section>
      <section>
        <h4>Lưu lượng · kỳ 5 phút</h4>
        {run?<PublishedFlow road={road} run={run} time={time}/>:<><Counts/><p>Chưa có kỳ 5 phút đã công bố.</p></>}
      </section>
      <section>
        <h4>Thời gian đi hết đoạn · ước tính</h4>
        <dl>
          <Pair label="Theo vận tốc hiện tại" value={travel} unit="giây"/>
          <Pair label="Khi thông thoáng" value={freeTravel} unit="giây"/>
        </dl>
        <p>Mốc mô hình {FREE_REFERENCE} km/h · chưa tính dừng đèn.</p>
      </section>
    </div>
    <details>
      <summary>Cách đọc số liệu và ví dụ 150 m</summary>
      <p>Xe đang chạy = tổng xe trừ xe dừng. Vận tốc chỉ tính xe đang chạy. Hàng chờ được so với chiều dài một hướng, không phản ánh phần trăm sức chứa của tất cả làn.</p>
      <p>Đếm xe đến và qua vạch dừng trong cùng kỳ 300 giây đã công bố. Kỳ này có thể sớm hơn khung đang xem. Không dùng lưu lượng xe quy đổi (PCU) để đếm xe thực.</p>
      <p>Thời gian ước tính = chiều dài (m) × 3,6 ÷ vận tốc (km/h). Mốc {FREE_REFERENCE} km/h dùng chung trong mô hình SUMO, chưa hiệu chỉnh theo từng đường. Cần thời điểm vào và ra của cùng xe để đo hành trình thực tế và dữ liệu lịch sử để xác định thời gian thông thường.</p>
      <p><b>Ví dụ minh họa riêng</b> · 150 m, 2 làn, 36 xe gồm 24 xe dừng và 12 xe chạy cho mật độ 120 xe/km/làn. Hàng chờ 105 m bằng 70% chiều dài đoạn. Nếu 120 xe vào và 95 xe qua vạch trong 5 phút, chênh lệch là 25 xe.</p>
      <p>Giữ vận tốc 8 km/h hoặc 35 km/h trên đoạn ví dụ cho thời gian 67,5 hoặc 15,4 giây. Hành trình đo được có thể dài hơn do thời gian chờ.</p>
    </details>
  </div>
}

