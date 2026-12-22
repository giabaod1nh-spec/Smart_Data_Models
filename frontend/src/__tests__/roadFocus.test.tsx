import {stopLaneLabel} from '@/utils/operationsLabels'
import type {TrafficLightResponse} from '@/types/realtime'
import {approachSignal} from '@/utils/approachSignals'
import {cleanup,fireEvent,render as renderView,screen,within} from '@testing-library/react'
import {afterEach,expect,it} from 'vitest'
import {MemoryRouter,Routes,Route} from 'react-router-dom'
import {TrafficMap} from '@/components/operations/TrafficMap'
import {ApproachMonitoringTable} from '@/components/intersection/ApproachMonitoringTable'
import {arms,laneDensity} from '@/utils/roadReadings'
import {getBundledNetwork} from '@/utils/liveNetworkGeometry'
import type {VehicleSensorResponse} from '@/types/realtime'

import {QueryClient,QueryClientProvider} from '@tanstack/react-query'

function render(ui: React.ReactElement) {
  const client = new QueryClient({defaultOptions:{queries:{retry:false}}})
  return renderView(ui,{wrapper:({children})=><QueryClientProvider client={client}>{children}</QueryClientProvider>})
}

afterEach(cleanup)

it('numbers stop lanes from one and preserves unknown lane identifiers',()=>{
  expect(stopLaneLabel('408246393#6_0')).toBe('Làn 1')
  expect(stopLaneLabel('-654858471#8_2')).toBe('Làn 3')
  expect(stopLaneLabel('unknown')).toBe('unknown')
})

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
  expect(table.getByText('Giao lộ M · Hướng Nam')).toBeTruthy()
  expect(table.getByText('Trương Định → Trần Quốc Thảo').closest('tr')?.dataset.selected).toBe('true')
  expect(table.getByText('13,5')).toBeTruthy()
  expect(table.getByText('88,3')).toBeTruthy()
  fireEvent.click(table.getByText('Lê Quý Đôn → Trần Quốc Thảo'))
  expect(screen.getByText('Đoạn đường không có xe.')).toBeTruthy()
  fireEvent.click(table.getByText('Điện Biên Phủ → Ngô Thời Nhiệm'))
  expect(screen.getByText('Đang chờ số đo từ cảm biến.')).toBeTruthy()
})

it('shows the lamp for each direction without requiring a speed sensor and updates the selected road',()=>{
  const lights=[
    {id:'north',trafficDirection:'NORTHBOUND',currentStatus:'GREEN'},
    {id:'south',trafficDirection:'SOUTHBOUND',currentStatus:'RED'},
    {id:'west',trafficDirection:'WESTBOUND',currentStatus:'YELLOW'},
  ] as TrafficLightResponse[]
  const panel=(stale=false)=><MemoryRouter initialEntries={['/?road=M-South']}>
    <ApproachMonitoringTable node="M" rows={[]} lights={lights} loading={false} stale={stale} time={32}/>
  </MemoryRouter>
  const view=render(panel())
  const selected=()=>view.container.querySelector('.road-light-title .approach-light')?.textContent
  expect(selected()).toBe('Đèn đỏ')
  const north=screen.getByRole('link',{name:/Lê Quý Đôn → Trần Quốc Thảo · Đèn xanh/})
  fireEvent.focus(north)
  expect(screen.getByRole('tooltip').textContent).toContain('Đèn xanh')
  fireEvent.click(north)
  expect(selected()).toBe('Đèn xanh')
  lights[0].currentStatus='YELLOW'
  view.rerender(panel(true))
  expect(selected()).toBe('Đèn vàng')
  expect(screen.getByText(/Lần ghi nhận cuối · chưa có/)).toBeTruthy()
  expect(approachSignal(['RED','GREEN']).label).toBe('Nhiều tín hiệu')
  expect(approachSignal([]).label).toBe('Chưa có tín hiệu')
  expect(approachSignal(['OFF']).label).toBe('Đèn tắt')
})

it('labels preview signals separately from Orion measurements',()=>{
  render(<MemoryRouter><ApproachMonitoringTable node="A" rows={[]} previewColors={{East:'green',West:'red'}}
    time={58} loading={false}/></MemoryRouter>)
  expect(screen.getByText(/TraCI · chỉ tín hiệu đèn/)).toBeTruthy()
  expect(screen.getByRole('link',{name:/Đèn xanh/})).toBeTruthy()
  expect(screen.getByRole('link',{name:/Đèn đỏ/})).toBeTruthy()
  expect(screen.getByRole('link',{name:/Chưa có tín hiệu/})).toBeTruthy()
})

