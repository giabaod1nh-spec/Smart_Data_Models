import {cleanup,fireEvent,render,screen,within} from '@testing-library/react'
import {afterEach,expect,it} from 'vitest'
import {MemoryRouter,Routes,Route} from 'react-router-dom'
import {TrafficMap} from '@/components/operations/TrafficMap'
import {ApproachMonitoringTable} from '@/components/intersection/ApproachMonitoringTable'
import {arms,laneDensity} from '@/utils/roadReadings'
import {getBundledNetwork} from '@/utils/liveNetworkGeometry'
import type {VehicleSensorResponse} from '@/types/realtime'

afterEach(cleanup)

it('uses all lane lengths once per monitored direction, including serial edges',()=>{
  const network=getBundledNetwork()
  expect(arms).toHaveLength(17)
  for(const arm of arms){
    const metres=network.edges.filter(e=>arm.sensingEdges.includes(e.id))
      .flatMap(e=>e.lanes??[]).reduce((sum,lane)=>sum+lane.length!,0)
    expect(laneDensity(arm,3)).toBeCloseTo(3000/metres)
    expect(laneDensity(arm,0)).toBe(0)
    expect(laneDensity(arm,null)).toBeNull()
  }
})

it('opens the clicked approach, keeps opposite directions distinct and handles empty sensors',()=>{
  const live={frameRef:{current:null},network:null,status:'disconnected' as const}
  const rows=['North','South'].map((direction,index)=>({
    id:direction,direction,signals:[],
    sensor:{vehicleCount:index*5,averageSpeed:index*13.5} as VehicleSensorResponse
  }))
  const view=render(<MemoryRouter initialEntries={['/operations']}><Routes>
    <Route path="/operations" element={<TrafficMap live={live}/>}/>
    <Route path="/intersections/:intersectionId" element={<ApproachMonitoringTable node="M" rows={rows} loading={false} time={32}/>}/>
  </Routes></MemoryRouter>)
  const road=view.container.querySelector('.map-stage a[aria-label*="Trương Định → Trần Quốc Thảo"]')!
  expect(road.getAttribute('href')).toContain('Intersection%3AM?road=M-South')
  fireEvent.click(road)
  const table=within(screen.getByRole('table'))
  expect(table.getByText('Trương Định → Trần Quốc Thảo').closest('tr')?.dataset.selected).toBe('true')
  expect(table.getByText('13,5')).toBeTruthy()
  expect(table.getByText('88,3')).toBeTruthy()
  fireEvent.click(table.getByText('Lê Quý Đôn → Trần Quốc Thảo'))
  expect(screen.getByText('Đoạn đường không có xe.')).toBeTruthy()
  fireEvent.click(table.getByText('Điện Biên Phủ → Ngô Thời Nhiệm'))
  expect(screen.getByText('Đang chờ số đo từ cảm biến.')).toBeTruthy()
})

