import {arms,type Grade} from './roadReadings'
import {getBundledNetwork} from './liveNetworkGeometry'
import {TRAFFIC_LOCATIONS} from './trafficPresentation'
import {samePublication,type ResearchPage} from '@/types/research'

export type Assessment={grade:Grade; lane?:string; minutes?:number; queue?:number; residual?:number; speed?:number}
export type LosReport={source:string; grades:Partial<Record<string,Assessment>>; preview?:boolean; end?:number}
export const palette={A:'#55dcac',B:'#55dcac',C:'#eed472',D:'#ffad60',E:'#ff8468',F:'#ff6687'}
export const advice:Record<Grade,string>={
  F:'Kiểm tra lối ra và sự cố tại nút kế tiếp. Nếu lối ra bị chặn, ưu tiên giải tỏa đoạn phía trước rồi mới xem xét tăng xanh.',
  E:'Kiểm tra xe còn chờ cuối pha xanh và khả năng tiếp nhận ở lối ra. Nếu lối ra thông, thử điều chỉnh thời gian xanh trong mô phỏng và so sánh hàng chờ các hướng.',
  D:'Theo dõi thêm hai chu kỳ. Nếu còn xe cuối xanh, đối chiếu thời điểm xe đến với lịch đèn và kiểm tra phối hợp giữa hai nút.',
  C:'Theo dõi lượng xe đến và hàng chờ trong chu kỳ tiếp theo. Kiểm tra lại nếu hàng xe tiếp tục dài thêm.',
  B:'Duy trì phương án hiện tại. Kiểm tra lại sau khi điều chỉnh đèn ở nút lân cận.',
  A:'Duy trì phương án hiện tại. Ưu tiên kiểm tra các hướng có mức phục vụ kém hơn.',
}
const stopLanes=arms.map(arm=>{
  const tls=TRAFFIC_LOCATIONS.intersections.find(i=>i.id===arm.intersectionId)?.tls
  const lanes=getBundledNetwork().edges.filter(e=>arm.sensingEdges.includes(e.id)&&e.to===tls)
    .flatMap(e=>e.lanes?.map(l=>l.id)??[])
  return {arm,lanes}
})

export function publishedLos(run:string,network?:ResearchPage,lanes?:ResearchPage):LosReport{
  const grades:LosReport['grades']={}
  const window=latestWindow(network)
  if(!window || !network || !lanes || network.publication.runId!==run ||
    network.publication.status!=='PUBLISHED'||!samePublication(network.publication,lanes.publication))
    return {grades,source:'Chưa có kỳ LOS đồng bộ cho lượt mô phỏng này'}
  const rows=new Map(lanes.items.filter(r=>r.purpose==='OPERATIONAL_60'&&r.startTime===window.startTime&&
    r.endTime===window.endTime&&r.revision===network.publication.revision&&r.resultId===network.publication.resultId)
    .map(r=>[r.scopeId,r.metrics.los?.value]))
  for(const {arm,lanes:ids} of stopLanes){
    const valid=ids.flatMap(lane=>{
      const grade=rows.get(lane)
      return typeof grade==='string'&&/^[A-F]$/.test(grade)?[{grade:grade as Grade,lane}]:[]
    })
    if(valid.length===arm.parallelLanes)grades[arm.id]=valid.sort((a,b)=>b.grade.localeCompare(a.grade))[0]
  }
  return {grades,end:window.endTime,source:'Gold · kỳ đã công bố '+window.startTime+'–'+window.endTime+' s mô phỏng'}
}

export function latestWindow(page?:ResearchPage){
  return page?.items.filter(r=>r.purpose==='OPERATIONAL_60'&&r.revision===page.publication.revision&&
    r.resultId===page.publication.resultId).sort((a,b)=>b.endTime-a.endTime)[0]
}

