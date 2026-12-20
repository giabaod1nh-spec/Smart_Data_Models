import {afterEach,expect,it,vi} from 'vitest'
import {cleanup,fireEvent,render,screen} from '@testing-library/react'
import {MemoryRouter} from 'react-router-dom'
import type {ResearchPage} from '@/types/research'
import {publishedLos} from '@/utils/operationsLos'
import {LosPriority} from '@/components/operations/LosPriority'
import {previewLos} from '@/hooks/useOperationsLos'
import {TrafficMap} from '@/components/operations/TrafficMap'

afterEach(cleanup)
function page(grades:string[]):ResearchPage{
  return {page:0,hasMore:false,publication:{runId:'r',resultId:'result',revision:1,status:'PUBLISHED',reason:''},
    items:grades.map((value,i)=>({purpose:'OPERATIONAL_60',startTime:60,endTime:120,resultId:'result',revision:1,
      grain:'lane',populationScope:'lane',definitionVersion:'test',details:{},
      scopeId:'408246393#6_'+i,metrics:{los:{value,unit:'grade',status:'VALID',population:'lane',
        numerator:null,denominator:null,reasons:[],evidence:{}}}}))}
}

it('uses the worst stop lane only with complete coverage for the same publication and window',()=>{
  const network=page(['A'])
  const lanes=page(['A','E','B'])
  expect(publishedLos('r',network,lanes).grades['A-South']).toEqual({grade:'E',lane:'408246393#6_1'})
  expect(publishedLos('r',network,page(['B','A'])).grades).toEqual({})
  expect(publishedLos('other',network,lanes).grades).toEqual({})
  lanes.items[1].endTime=60
  expect(publishedLos('r',network,lanes).grades).toEqual({})
  lanes.items[1].endTime=120
  lanes.publication.revision=2
  expect(publishedLos('r',network,lanes).grades).toEqual({})
})

it('prioritizes F, locates the selected road and filters down to uncongested approaches',()=>{
  const locate=vi.fn()
  render(<MemoryRouter><LosPriority report={previewLos} onLocate={locate}/></MemoryRouter>)
  expect(screen.getByText(/3 hướng cần kiểm tra/)).toBeTruthy()
  expect(screen.getByText(/Kiểm tra lối ra và sự cố/)).toBeTruthy()
  fireEvent.click(screen.getByText('Định vị trên bản đồ'))
  expect(locate).toHaveBeenCalledWith('M-South')
  fireEvent.click(screen.getByRole('button',{name:/A–B/}))
  expect(screen.queryByText('LOS F')).toBeNull()
  expect(screen.getByText(/Duy trì phương án/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:/E Ùn tắc/}))
  expect(screen.getByRole('link').getAttribute('href')).toContain('road=D-North')
})

it('never overlays preview grades on an actual simulation frame',()=>{
  vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue(null)
  const frame={simulationRunId:'r',simulationTime:1,seq:1,vehicles:[],trafficLights:[],
    statistics:{waitingVehicles:0,vehicleCount:0,averageSpeed:0}}
  const live={status:'connected' as const,frameRef:{current:frame},network:null}
  const view=render(<MemoryRouter><TrafficMap live={live} report={previewLos}/></MemoryRouter>)
  expect(screen.getByText(/LOS minh họa độc lập/)).toBeTruthy()
  expect(screen.queryByText(/Màu đường theo LOS/)).toBeNull()
  expect(view.container.querySelector('.map-trace[stroke="#ff6687"]')).toBeNull()
})

