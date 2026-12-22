import {useEffect, useId, useRef, useState, type MouseEvent, type PointerEvent, type FocusEvent} from 'react'
import {Link} from 'react-router-dom'
import {X} from 'lucide-react'
import { approachLabel } from '@/utils/operationsLabels'
import {laneDensity,levels,type Reading} from '@/utils/roadReadings'
import {numberVi as fmt} from '@/utils/trafficPresentation'
import '@/styles/map-inspector.css'

type Info = {id:string;title:string;subtitle:string;source:string;to:string;facts:string[]}
type Position = {id:string;left:number;top:number;above:boolean;pinned:boolean}

export function roadInfo(row:Reading & {queue?:number}, to:string, source:string):Info {
  const grade=row.grade
  const los=grade ? 'LOS '+grade+' · '+levels[grade] : ''
  const facts=[
      los,
      row.count==null?'Chưa có số đo':fmt(row.count)+' xe'+(row.stopped==null?'':' · '+fmt(row.stopped)+' xe dừng'),
      row.speed==null?'':'Vận tốc TB '+fmt(row.speed,1)+' km/h',
      row.count==null?'':'Mật độ '+fmt(laneDensity(row,row.count),1)+' xe/km/làn',
      fmt(row.length,2)+' m · '+row.parallelLanes+' làn',
      row.queue==null?'':'Hàng chờ '+fmt(row.queue)+' m',
    ].filter(Boolean)
  return {id:row.id,title:row.street,subtitle:approachLabel(row.intersectionId, row.key)+' · '+row.direction,source,to,facts}
}

export function useMapInspector(items:Info[]) {
  const [position,setPosition]=useState<Position|null>(null)
  const touch=useRef(false)
  const tooltipId=useId()
  const current=items.find(i=>i.id===position?.id)
  const close=()=>setPosition(null)
  useEffect(()=>{
    if(!position)return
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape')setPosition(null)}
    document.addEventListener('keydown',escape)
    return ()=>document.removeEventListener('keydown',escape)
  },[position])

  function show(id:string, element:Element, pointer?:{clientX:number;clientY:number}, pinned=false){
    const bounds=element.closest('svg')!.getBoundingClientRect()
    const anchor=element.getBoundingClientRect()
    const x=(pointer?.clientX??anchor.left+anchor.width/2)-bounds.left
    const y=(pointer?.clientY??anchor.top+anchor.height/2)-bounds.top
    const above=y>bounds.height/2
    setPosition({id,pinned,above,left:Math.max(6,Math.min(x+12,bounds.width-268)),top:y+(above?-12:12)})
  }
  function bind(id:string){
    const item=items.find(i=>i.id===id)!
    return {
      'aria-label':item.title+' · '+item.subtitle,
      'aria-describedby':current?.id===id?tooltipId:undefined,
      'data-inspected':current?.id===id||undefined,
      onPointerEnter:(event:PointerEvent)=>{
        if(event.pointerType!=='touch'&&!position?.pinned)show(id,event.currentTarget,event)
      },
      onPointerDown:(event:PointerEvent)=>{touch.current=event.pointerType==='touch'},
      onPointerLeave:()=>setPosition(p=>p?.id===id&&!p.pinned?null:p),
      onFocus:(event:FocusEvent)=>{if(!touch.current)show(id,event.currentTarget)},
      onBlur:()=>setPosition(p=>p?.id===id&&!p.pinned?null:p),
      onClick:(event:MouseEvent)=>{
        if(touch.current){
          event.preventDefault()
          touch.current=false
          show(id,event.currentTarget,undefined,true)
        }else close()
      },
    }
  }

  const inspector=current&&position&&<div className={'map-inspector'+(position.pinned?' is-pinned':'')}
    role={position.pinned?'group':'tooltip'} id={tooltipId}
    style={position.pinned?undefined:{left:position.left,top:position.top,transform:position.above?'translateY(-100%)':undefined}}>
    <strong>{current.title}</strong>
    <span>{current.subtitle}</span>
    <div>{current.facts.map(f=><span key={f}>{f}</span>)}</div>
    <small>{current.source}</small>
    {position.pinned&&<>
      <button aria-label="Đóng thông tin bản đồ" onClick={close}><X size={16}/></button>
      <Link to={current.to} onClick={close}>Xem chi tiết →</Link>
    </>}
  </div>
  return {bind,inspector,close,activeId:current?.id}
}
