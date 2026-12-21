import type {ResearchPage} from '@/types/research'
import type {LiveFrame} from '@/types/liveTraffic'
import type {Arm,Reading} from './roadReadings'
import {normalizeCardinalDirection} from '@/transforms/realtimeTransforms'

// Visualize/configuration/model_parameters.yaml: base_v_free_kmh (uncalibrated).
export const FREE_REFERENCE=50
export function movingCount(count?:number,stopped?:number){
  return count!=null&&stopped!=null&&Number.isInteger(count)&&Number.isInteger(stopped)&&
    stopped>=0&&count>=stopped?count-stopped:undefined
}
export function travelSeconds(length:number,speed?:number){
  return length>0&&speed!=null&&Number.isFinite(speed)&&speed>0?3.6*length/speed:undefined
}
export function roadMetrics(road:Reading,queue?:number){
  const moving=movingCount(road.count,road.stopped)
  const share=queue!=null&&Number.isFinite(queue)&&queue>=0&&road.length>0?100*queue/road.length:undefined
  return {moving,share,travel:moving===0?undefined:travelSeconds(road.length,road.speed),
    freeTravel:travelSeconds(road.length,FREE_REFERENCE)}
}

// Match the moving-only speed used by snapshot_provider.py. One frame, one approach.
export function previewReading(frame:LiveFrame,arm:Arm){
  const cars=frame.vehicles.filter(v=>arm.sensingEdges.includes(v.road))
  const count=cars.length
  if(cars.some(v=>!Number.isFinite(v.speed)||v.speed<0))return {count}
  const moving=cars.filter(v=>v.speed>=.1)
  return {count,stopped:count-moving.length,
    speed:moving.length?moving.reduce((sum,v)=>sum+v.speed*3.6,0)/moving.length:undefined}
}

// Gold's directional veh/h rates refer to the whole closed window, unlike instantaneous PCU/s.
function windowCount(rate:unknown){
  if(typeof rate!=='number'||!Number.isFinite(rate)||rate<0)return undefined
  const count=rate*300/3600
  return Math.abs(count-Math.round(count))<.0001?Math.round(count):undefined
}
export function flowWindow(page:ResearchPage|undefined,run:string,road:Arm,time?:number|null){
  if(!page||page.publication.status!=='PUBLISHED'||page.publication.runId!==run||time==null)return
  const row=page.items.filter(item=>{
    const [node,key,...extra]=item.scopeId.split('/')
    return item.resultId===page.publication.resultId&&item.revision===page.publication.revision&&
      item.purpose==='OPERATIONAL_300'&&item.endTime<=time&&item.endTime-item.startTime===300&&
      node===road.intersectionId&&!extra.length&&normalizeCardinalDirection(key)===road.key
  }).sort((a,b)=>b.endTime-a.endTime)[0]
  if(!row)return
  return {start:row.startTime,end:row.endTime,
    entered:windowCount(row.metrics.approach_arrival_flow_veh_h?.value),
    served:windowCount(row.metrics.stop_line_served_flow_veh_h?.value)}
}

