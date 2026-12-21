import {useEffect, useState, type RefObject} from 'react'
import type {LiveFrame,LiveVehicle} from '@/types/liveTraffic'

// Interpolate between observations only. Never continue a route past its last sample.
export function pose(v:LiveVehicle, other:LiveVehicle|undefined, weight:number, seconds:number){
  if(!other || weight<=0 || seconds<=0 || seconds>1 || v.id!==other.id)return v
  const dx=other.x-v.x, dy=other.y-v.y
  const turn=((other.angle-v.angle+540)%360)-180
  const distance=Math.hypot(dx,dy)
  if(distance>Math.max(v.speed,other.speed)*seconds+1 || Math.abs(turn)>70)return v
  return {x:v.x+dx*weight,y:v.y+dy*weight,angle:v.angle+turn*weight}
}

export function appendFrame(frames:LiveFrame[], next:LiveFrame) {
  const last=frames.at(-1)
  if(!Number.isFinite(next.simulationTime)||!Number.isFinite(next.seq))return false
  if(last?.simulationRunId===next.simulationRunId && last){
    if(next.seq<=last.seq)return false
    if(next.simulationTime<last.simulationTime)frames.length=0
  } else frames.length=0
  frames.push(next)
  while(frames.length>600 || next.simulationTime-frames[0].simulationTime>120)frames.shift()
  return true
}

// Parent keys this component by run and generation. Scrubbing never sends SUMO commands.
export function useMapPlayback(
  stream:RefObject<LiveFrame|null>, runId:string|undefined,
  subscribe?: (receive:(f:LiveFrame)=>void)=>()=>void,
){
  const [buffer,setBuffer]=useState<LiveFrame[]>([])
  const [intervalMs,setIntervalMs]=useState(0)
  const [stale,setStale]=useState(false)
  const [snapshot,setSnapshot]=useState<LiveFrame[]|null>(null)
  const [cursor,setCursor]=useState(0)
  const [playing,setPlaying]=useState(false)
  const following=!snapshot
  const frames=snapshot??buffer
  const start=frames[0]?.simulationTime??0
  const end=frames.at(-1)?.simulationTime??0

  useEffect(()=>{
    const recent:LiveFrame[]=[]
    let received=performance.now()
    const receive=(frame:LiveFrame)=>{
      if(!frame.simulationRunId || (runId && frame.simulationRunId!==runId))return
      if(!appendFrame(recent,frame))return
      const now=performance.now()
      const gap=now-received
      setIntervalMs(gap>500?0:gap)
      received=now
      setStale(false)
      setBuffer(recent.slice())
    }
    if(stream.current)receive(stream.current)
    const unsubscribe=subscribe?.(receive)
    const timer=window.setInterval(()=>{
      if(!subscribe && stream.current)receive(stream.current)
      setStale(performance.now()-received>4000)
    },subscribe?500:100)
    return ()=>{unsubscribe?.();window.clearInterval(timer)}
  },[stream,runId,subscribe])

  const atEnd=cursor>=end
  useEffect(()=>{
    if(!playing||following||atEnd)return
    let previous=performance.now()
    const timer=window.setInterval(()=>{
      const now=performance.now()
      const delta=(now-previous)/1000
      previous=now
      setCursor(t=>Math.min(end,t+delta))
    },40)
    return ()=>window.clearInterval(timer)
  },[playing,following,end,atEnd])

  let index=frames.length-1
  while(!following && index>0 && frames[index].simulationTime>cursor)index--
  const frame=frames[index]??null
  const next=frames[index+1]
  const fraction=next?(cursor-frame.simulationTime)/(next.simulationTime-frame.simulationTime):0
  function seek(time:number){
    if(following)setSnapshot(buffer)
    setPlaying(false)
    setCursor(time)
  }
  function toggle(){
    if(following){ seek(end); return }
    if(atEnd)setCursor(start)
    setPlaying(atEnd||!playing)
  }
  function resume(){setSnapshot(null);setPlaying(false)}
  return {frame,start,end,time:following?end:cursor,following,stale,seek,toggle,resume,
    previous:following?frames[index-1]:undefined, intervalMs, next, fraction,
    playing:following?!!frame&&!stale:playing&&!atEnd}
}
