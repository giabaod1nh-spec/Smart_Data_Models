/// <reference types="node" />
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { httpClient } from '@/api/httpClient'
import { LaneHeatmap, useLaneRun, worst } from '@/components/analytics/vi/LaneLos'
import { ApproachMonitoringTable } from '@/components/intersection/ApproachMonitoringTable'
import { MemoryRouter } from 'react-router-dom'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

function Heat({id}:{id:string}){
  const run = useLaneRun(id)
  return run ? <LaneHeatmap run={run}/> : <p>waiting</p>
}
function show(id:string, road=false){
  const client = new QueryClient()
  render(<MemoryRouter initialEntries={['/?road=A-West']}><QueryClientProvider client={client}>
    {road ? <ApproachMonitoringTable node="A" run={id} rows={[]} loading={false}/> : <Heat id={id}/>}
  </QueryClientProvider></MemoryRouter>)
}
const lane = {id:'lane',node:'A',approach:'South',los:'A',delay:11,q:100,served:2,reasons:[],floor:false,fit:false,g14:false}
it('requires all lanes for direction and selects maximum delay',()=>{
  expect(worst([lane,{...lane,los:null,delay:null}])).toBeUndefined()
  expect(worst([lane,{...lane,los:'C',delay:45}])?.los).toBe('C')
})
it('never substitutes an unrelated run',async()=>{
  const get=vi.spyOn(httpClient,'get').mockResolvedValue({data:{data:[{snapshot:{demand:{simulation_run_id:'other'}}}]}})
  show('target')
  expect(get).toHaveBeenCalledWith('/api/analytics/los23',expect.objectContaining({params:{runId:'target'}}))
  expect(screen.queryByRole('table')).toBeNull()
})
it.runIf(import.meta.env.VITE_LOS23_INTEGRATION==='1')('renders Spring window data in both Analytics and intersection details',async()=>{
  const {readFileSync}=await import('node:fs')
  const data=JSON.parse(readFileSync('../server/target/los23-response.json','utf8'))
  const id=data.data.find((r:{snapshot:{windows?:unknown[]}})=>r.snapshot.windows?.length)?.snapshot.demand.simulation_run_id
  expect(id).toBeTruthy()
  vi.spyOn(httpClient,'get').mockResolvedValue({data})
  show(id)
  fireEvent.click(await screen.findByText('Từng làn'))
  const table=within(screen.getAllByRole('table')[0])
  expect(table.getAllByRole('row')).toHaveLength(24)
  expect(table.getAllByRole('button')).toHaveLength(23*8)
  expect(screen.getByRole('link').getAttribute('href')).toContain('losRun='+id)
  fireEvent.click(table.getAllByRole('button')[0])
  expect(screen.getAllByText('Không có nhu cầu ròng').length).toBeGreaterThan(0)
  fireEvent.click(screen.getByText('5 phút trượt'))
  expect(table.getAllByRole('button')).toHaveLength(23*4)
  cleanup()
  show(id,true)
  const section=within(await screen.findByRole('region',{name:'Diễn biến mức phục vụ'}))
  expect(section.getByText(/Kỳ cuối đã chốt · 360–420 s/)).toBeTruthy()
  expect(section.getAllByRole('button',{name:/s · LOS/})).toHaveLength(7)
  expect(section.getByText('LOS A · Thông thoáng')).toBeTruthy()
  expect(section.queryByRole('table')).toBeNull()
  fireEvent.click(section.getByRole('button',{name:/^60–120 s · LOS/}))
  expect(section.getByText(/Kỳ đang xem · 60–120 s/)).toBeTruthy()
  fireEvent.click(section.getByText('Chi tiết 1 làn'))
  expect(section.getByText('35114553#3_0')).toBeTruthy()
})
