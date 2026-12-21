import {normalizeCardinalDirection} from '@/transforms/realtimeTransforms'
import type {TrafficLightResponse} from '@/types/realtime'
import type {ApproachRow} from './intersectionDetail'
import type {Reading} from './roadReadings'

const states = {
  RED: {label:'Đèn đỏ',color:'#ff747a'},
  YELLOW: {label:'Đèn vàng',color:'#ffcf54'},
  GREEN: {label:'Đèn xanh',color:'#4ce3a3'},
  OFF: {label:'Đèn tắt',color:'#a3aebe'},
  MIXED: {label:'Nhiều tín hiệu',color:'#d8c3ff'},
  UNKNOWN: {label:'Chưa có tín hiệu',color:'#98aabb'},
}

export type ApproachSignal = (typeof states)[keyof typeof states]
export type SignalRoad = Reading & {signal:ApproachSignal}

export function approachSignal(values:(string|null|undefined)[]):ApproachSignal {
  const codes=new Set(values.map(s=>s?.trim().toUpperCase()||'UNKNOWN'))
  const code=codes.size>1?'MIXED':[...codes][0]
  return Object.prototype.hasOwnProperty.call(states,code)?states[code as keyof typeof states]:states.UNKNOWN
}

export function approachLights(direction:string,row:ApproachRow|undefined,lights:TrafficLightResponse[]){
  // Prefer a sensor's explicit reference. A missing sensor must not hide an independently reported lamp.
  return row?.signals.length || row?.sensor?.refTrafficLight
    ?row.signals:lights.filter(l=>normalizeCardinalDirection(l.trafficDirection)===direction)
}

export function reportedSignal(direction:string,row:ApproachRow|undefined,lights:TrafficLightResponse[]){
  return approachSignal(approachLights(direction,row,lights).map(l=>l.currentStatus))
}

