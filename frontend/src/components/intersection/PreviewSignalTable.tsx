import {useEffect,useState} from 'react'
import {useLiveVehicleStream} from '@/hooks/useLiveVehicleStream'
import {ApproachMonitoringTable} from './ApproachMonitoringTable'

// Only the offline UI preview without an Orion selection can use unscoped TraCI signals.
export function PreviewSignalTable({node}:{node:string}){
  const {frame,status}=useLiveVehicleStream(true)
  const time=frame?.simulationTime
  const run=frame?.simulationRunId
  const [expired,setExpired]=useState<{time?:number;run?:string}>()
  useEffect(()=>{
    if(time==null)return
    const timer=window.setTimeout(()=>setExpired({time,run}),4000)
    return ()=>window.clearTimeout(timer)
  },[time,run])
  const [first,setFirst]=useState<{run?:string;time?:number}>()
  // A new subscriber can receive a cached frame while SUMO is paused.
  if(first?.run!==run)setFirst({run,time})
  const light=frame?.trafficLights.find(l=>l.intersectionId===node)
  const stale=status!=='connected'||first?.time===time||(expired!=null&&expired.time===time&&expired.run===run)
  return <ApproachMonitoringTable node={node} rows={[]} loading={false} time={time}
    previewFrame={frame} previewColors={light?.colors??{}} stale={stale}/>
}

