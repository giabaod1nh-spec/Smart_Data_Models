import {useMemo} from 'react'
import {Link} from 'react-router-dom'
import {getBundledNetwork} from '@/utils/liveNetworkGeometry'
import {laneDensity, type Reading} from '@/utils/roadReadings'
import {numberVi as fmt, TRAFFIC_LOCATIONS} from '@/utils/trafficPresentation'
import {roadInfo,useMapInspector} from '@/components/operations/MapInspector'

export function RoadFocus({roads,selected,link,source}:{
  roads:Reading[]; selected:Reading; link:(id:string)=>string; source:string
}){
  const inspect=useMapInspector(roads.map(r=>roadInfo(r,link(r.id),source)))
  const node=selected.intersectionId
  const network=getBundledNetwork()
  const geometry=useMemo(()=>{
    const tls=TRAFFIC_LOCATIONS.intersections.find(i=>i.id===node)?.tls
    const center=network.junctions.find(j=>j.id===tls)
    if(!center)return null
    const edges=network.edges.map(edge=>({
      id:edge.id,points:edge.shape,d:'M'+edge.shape.map(([x,y])=>x+','+(-y)).join(' L'),
      width:edge.numLanes*3.2,
    }))
    return {center,edges}
  },[network,node])
  if(!geometry)return null
  const {center,edges}=geometry
  const paths=roads.map(road=>({road,segments:edges.filter(e=>road.sensingEdges.includes(e.id))}))
  const points=paths.flatMap(p=>p.segments.flatMap(s=>s.points))
  const radius=Math.max(45,...points.map(([x,y])=>Math.max(Math.abs(x-center.x),Math.abs(y-center.y))))+9
  return <div className="road-focus">
    <div className="map-stage">
      <svg viewBox={[center.x-radius*1.35,-center.y-radius,radius*2.7,radius*2].join(' ')}
        aria-label={'Các đoạn đường vào giao lộ '+node}>
        <g stroke="#354655" strokeLinecap="round" fill="none">
          {edges.map(e=><path key={e.id} d={e.d} strokeWidth={e.width}/>)}
        </g>
        {paths.map(({road,segments})=>{
          const active=selected.id===road.id
          const d=segments.map(e=>e.d).join(' ')
          return <Link key={road.id} to={link(road.id)} replace preventScrollReset
            aria-current={active?'true':undefined} {...inspect.bind(road.id)}>
            <path className="map-hit" d={d}/>
            <path className="map-trace" d={d} fill="none" strokeLinecap="round"
              stroke={inspect.activeId===road.id?'white':active?'#67dcff':'#7694a8'}
              strokeWidth={active?6:4} vectorEffect="non-scaling-stroke"/>
          </Link>
        })}
        <g transform={'translate('+center.x+' '+(-center.y)+')'} pointerEvents="none">
          <circle r={radius*.085} fill="#0a1722" stroke="#addced" strokeWidth={radius*.009}/>
          <text textAnchor="middle" dy=".35em" fill="white" fontSize={radius*.1}>{node}</text>
        </g>
      </svg>
      {inspect.inspector}
    </div>
    <div className="road-summary" aria-live="polite">
      <div className="road-meta">{fmt(selected.length,2)} m · {selected.parallelLanes} làn · {fmt(selected.count)} xe</div>
      <h3>{selected.street}</h3>
      <p>{selected.direction}</p>
      <dl>
        <div><dt>Vận tốc trung bình</dt><dd>{fmt(selected.speed,1)} <small>km/h</small></dd></div>
        <div><dt>Mật độ</dt><dd>{fmt(laneDensity(selected,selected.count),1)} <small>xe/km/làn</small></dd></div>
      </dl>
      <p>{selected.count===0?'Đoạn đường không có xe.':selected.count==null?'Đang chờ số đo từ cảm biến.':
        fmt(selected.count)+' xe ÷ '+fmt(selected.laneMetres/1000,5)+' km làn'}</p>
    </div>
  </div>
}

