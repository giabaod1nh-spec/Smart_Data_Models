import {useLayoutEffect, useRef} from 'react'
import type {LiveFrame, LiveNetworkGeometry, LiveVehicle} from '@/types/liveTraffic'

import {pose} from './useMapPlayback'

type Props = {
  network: LiveNetworkGeometry
  viewport: number[]
  frame: LiveFrame | null
  previous?: LiveFrame
  intervalMs: number
  next?: LiveFrame
  fraction: number
}

function drawVehicle(ctx:CanvasRenderingContext2D, network:LiveNetworkGeometry, v:LiveVehicle,
  point:Pick<LiveVehicle,'x'|'y'|'angle'>){
  if(![point.x,point.y,point.angle].every(Number.isFinite))return
  const type=network.vTypes?.[v.type]
  const kind=type?.guiShape || type?.vClass || v.type
  const bike=/motor|bike|cycle|scooter/i.test(kind)
  const heavy=/truck|bus|coach/i.test(kind)
  const width=v.width && v.width>0?v.width:type?.width || (bike?0.7:heavy?2.5:1.8)
  const length=v.length && v.length>0?v.length:type?.length || (bike?2:heavy?10:5)
  // TraCI reports the middle of the front bumper, clockwise from north.
  ctx.save()
  ctx.translate(point.x,730-point.y)
  ctx.rotate(point.angle*Math.PI/180)
  ctx.fillStyle=v.speed<0.1?'#ffba53':'#75d9ff'
  ctx.fillRect(-width/2,0,width,length)
  ctx.fillStyle='#143447'
  if(bike)ctx.fillRect(-width*.35,length*.35,width*.7,length*.3)
  else {
    ctx.fillRect(-width*.4,length*.14,width*.8,length*.14)
    if(!heavy)ctx.fillRect(-width*.38,length*.72,width*.76,length*.1)
  }
  ctx.restore()
}

export function MapVehicles({network,viewport,frame,previous,intervalMs,next,fraction}:Props){
  const ref=useRef<HTMLCanvasElement>(null)
  const [x,y,width,height]=viewport
  useLayoutEffect(()=>{
    const canvas=ref.current
    if(!canvas || !frame)return
    const ctx=canvas.getContext('2d')
    if(!ctx)return
    const neighbor=previous??next
    const adjacent=neighbor && neighbor.simulationRunId===frame.simulationRunId &&
      Math.abs(neighbor.seq-frame.seq)===1
    const seconds=adjacent?Math.abs(neighbor.simulationTime-frame.simulationTime):0
    const vehicles=new Map(adjacent?neighbor.vehicles.map(v=>[v.id,v]):[])
    const duration=previous && adjacent && seconds<=1?intervalMs:0
    const started=performance.now()
    let animation=0
    const draw=()=>{
      const weight=duration?Math.min(1,Math.max(0,1-(performance.now()-started)/duration)):fraction
      ctx.setTransform(canvas.width/width,0,0,canvas.height/height,-x*canvas.width/width,-y*canvas.height/height)
      ctx.clearRect(x,y,width,height)
      for(const v of frame.vehicles){
        drawVehicle(ctx,network,v,pose(v,vehicles.get(v.id),weight,seconds))
      }
      if(duration && weight>0)animation=requestAnimationFrame(draw)
    }
    const resize=()=>{
      cancelAnimationFrame(animation)
      const bounds=canvas.getBoundingClientRect()
      const ratio=Math.max(2,window.devicePixelRatio)
      const w=Math.ceil((bounds.width||width)*ratio)
      const h=Math.ceil((bounds.height||height)*ratio)
      if(canvas.width!==w)canvas.width=w
      if(canvas.height!==h)canvas.height=h
      draw()
    }
    resize()
    const observer=typeof ResizeObserver==='undefined'?null:new ResizeObserver(()=>{
      const bounds=canvas.getBoundingClientRect()
      if(bounds.width && Math.ceil(bounds.width*Math.max(2,window.devicePixelRatio))!==canvas.width)resize()
    })
    observer?.observe(canvas)
    return ()=>{observer?.disconnect();cancelAnimationFrame(animation)}
  },[frame,previous,next,intervalMs,fraction,network,x,y,width,height])
  if(!frame)return null
  return <foreignObject x={x} y={y} width={width} height={height} pointerEvents="none" aria-hidden="true">
    <canvas ref={ref} style={{display:'block',width:'100%',height:'100%'}}/>
  </foreignObject>
}
