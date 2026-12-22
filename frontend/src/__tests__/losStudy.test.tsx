/// <reference types="node" />
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import type { ResearchRow } from '@/types/research'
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
it('keeps polling after the first live minute and excludes warm-up windows',async()=>{
  const response = (seconds:number) => {
    const lanes = Array.from({length:23},(_,i)=>({...lane,id:'lane'+i,stages:{report:lane}}))
    const windows = Array.from({length:seconds/60},(_,i)=>({start:i*60,end:i*60+60,lanes,conditions:{A:['normal','peak']}}))
    return {data:{data:[{snapshot:{schema:'los23.v1',progressive:true,demand:{simulation_run_id:'active'},seconds,lanes,windows}}]}}
  }
  vi.spyOn(httpClient,'get').mockResolvedValueOnce(response(180)).mockResolvedValue(response(240))
  show('active')
  expect(await screen.findByText('Tỷ trọng thời gian theo mức phục vụ')).toBeTruthy()
  expect(await screen.findByRole('columnheader',{name:'180'}, {timeout:5000})).toBeTruthy()
  expect(screen.getByRole('columnheader',{name:'120'})).toBeTruthy()
  expect(screen.queryByRole('columnheader',{name:'0'})).toBeNull()
  expect(screen.queryByRole('columnheader',{name:'60'})).toBeNull()
  expect(screen.getByText('A 120 s (100%)')).toBeTruthy()
},7000)

it('ranks post-warm-up minute means and keeps individual heatmap grades when inspecting a cell',()=>{
  const first = {start:120,end:180,lanes:[
    {...lane,delay:145,los:'F'},
    {...lane,node:'D',id:'d_0',delay:null,los:null,estimate:{source:'expanded' as const,seconds:120,delay:80,los:'E'}},
  ]}
  const last = {start:180,end:240,lanes:[lane,{...lane,node:'D',id:'d_0',delay:44,los:'C'}]}
  const run = {id:'active',windows:[first,last],all:{...first,end:240}}
  const metric = (value: number, unit: string) => ({
    value, unit, numerator: value, denominator: 1, status: 'AVAILABLE', population: 'all', reasons: [], evidence: {},
  })
  const direction = (scopeId: string, density: number, speed: number): ResearchRow => ({
    scopeId, startTime: 120, endTime: 180, details: {}, grain: 'direction', purpose: 'OPERATIONAL_60',
    populationScope: 'all', definitionVersion: 'v1', resultId: 'active', revision: 1,
    metrics: {
      average_density_veh_km_lane: metric(density, 'veh/km/lane'),
      average_speed_kmh: metric(speed, 'km/h'),
    },
  })
  const directions = [direction('A/South', 25, 30), direction('D/South', 55, 0)]
  const {container}=render(<MemoryRouter><LaneHeatmap run={run} overview={{scope:'A/South',network:[],directions,intersections:[],select:vi.fn()}}/></MemoryRouter>)
  const heat = container.querySelector('.ta-heat tbody')!
  const cells = heat.querySelectorAll('td button')
  expect(Array.from(cells, cell => cell.textContent)).toEqual(['F','A','—','C'])
  const checkRanking = () => {
    expect(heat.querySelector('th')?.textContent).toContain('A /')
    const ranking = container.querySelector('.research-table tbody')!
    expect(ranking.querySelector('button')?.textContent).toContain('1. A /')
    expect(ranking.querySelector('td:nth-child(2)')?.textContent).toBe('E')
    expect(screen.getByRole('columnheader', {name:'LOS toàn khoảng'})).toBeTruthy()
    expect(screen.getByRole('columnheader', {name:'LOS phút cuối'})).toBeTruthy()
    expect(ranking.querySelector('td:nth-child(3)')?.textContent).toBe('A')
    expect(ranking.querySelector('td:nth-child(4)')?.textContent).toBe('78')
    expect(ranking.querySelector('tr:nth-child(2) td:nth-child(4)')?.textContent).toBe('44')
    expect(container.querySelector('.ta-cards .ta-grade')?.textContent).toBe('E')
    const captions = container.querySelectorAll('.ta-cards article > small')
    expect(captions[0].textContent).toContain('D / Nam · 55 xe/km/làn')
    expect(captions[1].textContent).toContain('Thấp nhất · D / Nam · 0 km/h')
    expect(captions[2].textContent).toBe('A / Nam · Phút cuối 11 giây/xe · LOS A')
    expect(container.querySelector('.ta-cards article:nth-child(3) strong')?.textContent).toContain('78 giây/xe')
    expect(container.querySelector('.ta-cards')?.textContent).toContain('1 / 2')
  }
  checkRanking()
  expect(container.querySelector('.research-context .ta-grade')?.textContent).toBe('A')
  fireEvent.click(cells[0])
  checkRanking()
  expect(container.querySelector('.research-context .ta-grade')?.textContent).toBe('F')
  expect(container.querySelector('.ta-cards')?.textContent).not.toMatch(/LOS23|Trung bình theo khoảng|Theo mẫu xe/)
})

it('uses A for confirmed empty lanes only, preserving unknown coverage',()=>{
  const empty = {...lane,clear:true,delay:null,los:null}
  expect(assessment([empty]).clear).toBe(true)
  expect(assessment([empty]).critical).toBeUndefined()
  expect(assessment([empty,{...empty,clear:false}]).partial).toBe(true)
  const first = {start:120,end:180,lanes:[empty]}
  const last = {start:180,end:240,lanes:[{...empty,clear:false}]}
  const run = {id:'empty',windows:[first,last],all:{...first,end:240}}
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
  expect(container.querySelector('.ta-cards article:nth-child(3) > small')?.textContent).toBe('A / Nam · Phút cuối · LOS —')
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
  expect(table.getAllByRole('columnheader')).toHaveLength(7)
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
