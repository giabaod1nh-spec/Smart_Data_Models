/// <reference types="node" />
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { httpClient } from '@/api/httpClient'
import { LaneHeatmap, useLaneRun, worst } from '@/components/analytics/vi/LaneLos'
import { ApproachMonitoringTable } from '@/components/intersection/ApproachMonitoringTable'
import { assessment } from '@/components/analytics/vi/operationalLos'
import { MemoryRouter } from 'react-router-dom'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

function Heat({id}:{id:string}){
  const run = useLaneRun(id)
  return run ? <LaneHeatmap run={run} overview={{scope:'',network:[],directions:[],intersections:[],select:vi.fn()}}/> : <p>waiting</p>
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
it('keeps polling after the first live minute and retains the first window',async()=>{
  const response = (seconds:number) => {
    const lanes = Array.from({length:23},(_,i)=>({...lane,id:'lane'+i,stages:{report:lane}}))
    const windows = Array.from({length:seconds/60},(_,i)=>({start:i*60,end:i*60+60,lanes,conditions:{A:['normal','peak']}}))
    return {data:{data:[{snapshot:{schema:'los23.v1',progressive:true,demand:{simulation_run_id:'active'},seconds,lanes,windows}}]}}
  }
  vi.spyOn(httpClient,'get').mockResolvedValueOnce(response(60)).mockResolvedValue(response(120))
  show('active')
  expect(await screen.findByText('Tỷ trọng thời gian theo mức phục vụ')).toBeTruthy()
  expect(await screen.findByRole('columnheader',{name:'60'}, {timeout:5000})).toBeTruthy()
  expect(screen.getByRole('columnheader',{name:'0'})).toBeTruthy()
  expect(screen.getByText('A 120 s (100%)')).toBeTruthy()
},7000)

it('synchronizes the selected interval across LOS23, KPI, ranking and detail',()=>{
  const missing = {...lane,id:'a_1',delay:null,los:null,reasons:['NO_DEMAND']}
  const first = {start:0,end:60,lanes:[{...lane,id:'a_0'},missing]}
  const last = {start:60,end:120,lanes:[{...missing,id:'a_0',estimate:{source:'observed' as const,vehicles:2,seconds:60,delay:44,los:'C'}},missing]}
  const run = {id:'active',windows:[first,last],all:{...first,end:120}}
  const {container}=render(<MemoryRouter><LaneHeatmap run={run} overview={{scope:'A/South',network:[],directions:[],intersections:[],select:vi.fn()}}/></MemoryRouter>)
  function check(letter:string) {
    for (const selector of ['.ta-heat [aria-pressed=true]','.ta-cards .ta-grade','.research-table tbody .ta-grade','.research-context .ta-grade']) {
      expect(container.querySelector(selector)?.textContent).toBe(letter)
    }
  }
  check('C')
  expect(container.querySelector('.research-table')?.textContent).toContain('1/2 làn')
  expect(container.querySelector('.ta-cards')?.textContent).toContain('tổn thất quan sát')
  fireEvent.click(container.querySelector('.ta-heat td button')!)
  check('A')
  expect(container.querySelector('.ta-cards')?.textContent).not.toContain('tổn thất quan sát')
})

it('uses A for confirmed empty lanes only, preserving unknown coverage',()=>{
  const empty = {...lane,clear:true,delay:null,los:null}
  expect(assessment([empty]).clear).toBe(true)
  expect(assessment([empty]).critical).toBeUndefined()
  expect(assessment([empty,{...empty,clear:false}]).partial).toBe(true)
  const first = {start:0,end:60,lanes:[empty]}
  const last = {start:60,end:120,lanes:[{...empty,clear:false}]}
  const run = {id:'empty',windows:[first,last],all:{...first,end:120}}
  const {container}=render(<MemoryRouter><LaneHeatmap run={run} overview={{scope:'A/South',network:[],directions:[],intersections:[],select:vi.fn()}}/></MemoryRouter>)
  const cells = container.querySelectorAll('.ta-heat td button')
  expect(cells[0].textContent).toBe('A')
  expect(cells[0].getAttribute('title')).toContain('A quy ước')
  expect(cells[1].textContent).toBe('—')
  expect(screen.getByText('A 60 s (50%)')).toBeTruthy()
  expect(screen.getByText('Thiếu 60 s (50%)')).toBeTruthy()
  fireEvent.click(cells[0])
  expect(container.querySelector('.ta-cards .ta-grade')?.textContent).toBe('A')
  expect(container.querySelector('.research-table .ta-grade')?.textContent).toBe('A')
  expect(container.querySelector('.research-table tbody td:nth-child(3)')?.textContent).toBe('—')
  expect(container.querySelector('.research-context .ta-grade')?.textContent).toBe('A')
  expect(assessment([lane,{...lane,delay:96,los:'E'},empty]).critical?.los).toBe('E')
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
  await screen.findByText('Tỷ trọng thời gian theo mức phục vụ')
  const table=within(screen.getAllByRole('table')[0])
  expect(table.getAllByRole('row').length).toBeGreaterThan(1)
  expect(table.getAllByRole('columnheader')).toHaveLength(9)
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
