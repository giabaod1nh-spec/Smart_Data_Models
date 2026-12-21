import { TRAFFIC_LOCATIONS, intersectionName } from './trafficPresentation'
import type { LiveFrame } from '@/types/liveTraffic'

const from: Record<string,string> = {
  'M-South':'Trương Định', 'M-North':'Lê Quý Đôn', 'M-West':'Điện Biên Phủ', 'M-East':'Nguyễn Đình Chiểu',
  'A-East':'Ngô Thời Nhiệm', 'B-North':'Trần Quốc Thảo', 'C-South':'Trần Quốc Thảo', 'D-West':'Ngô Thời Nhiệm',
}
const side: Record<string,string> = {North:'nhánh Bắc',South:'nhánh Nam',East:'nhánh Đông',West:'nhánh Tây'}
export const arms = TRAFFIC_LOCATIONS.approaches.map(a => {
  const id = a.intersectionId + '-' + a.key
  const target = intersectionName(a.intersectionId).split(' – ').find(s=>s!==a.street)
  return {...a,id, direction: (from[id] ?? side[a.key]) + ' → ' + target, length: a.laneMetres / a.parallelLanes}
})
export const levels = {A:'Thông thoáng',B:'Thông thoáng',C:'Đông xe',D:'Di chuyển chậm',E:'Ùn tắc',F:'Ùn nghiêm trọng'}
export type Grade = keyof typeof levels
export type Arm = typeof arms[number]
export type Reading = Arm & { grade?:Grade; count?:number; stopped?:number; speed?:number }

// One sensor can cover several consecutive edges. laneMetres sums all their lane lengths.
export function laneDensity(arm:Arm, count:number|null|undefined){
  return count!=null && Number.isFinite(count) && count>=0 && arm.laneMetres>0
    ? count*1000/arm.laneMetres : null
}

export function readRoads(frame: LiveFrame | null, edgeIds: Set<string>): Reading[] {
  return arms.map(a=>{
    if (!frame || !a.sensingEdges.every(id=>edgeIds.has(id))) return a
    const cars = frame.vehicles.filter(v=>a.sensingEdges.includes(v.road))
    const valid = cars.every(v=>Number.isFinite(v.speed) && v.speed>=0)
    return {...a, count:cars.length, stopped:valid ? cars.filter(v=>v.speed<.1).length : undefined,
      speed: valid && cars.length ? cars.reduce((s,v)=>s+v.speed*3.6,0)/cars.length : undefined}
  })
}
export function detailLink(row:Arm){
  return '/intersections/'+encodeURIComponent('urn:ngsi-ld:Intersection:'+row.intersectionId)
    +'?road='+encodeURIComponent(row.id)+'&from=operations'
}
