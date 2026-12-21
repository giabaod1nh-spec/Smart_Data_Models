import {cleanup,fireEvent,render,screen,within} from '@testing-library/react'
import {MemoryRouter} from 'react-router-dom'
import {afterEach,expect,it} from 'vitest'
import type {TrafficLightResponse} from '@/types/realtime'
import {IntersectionSignalPanel} from '@/components/intersection/IntersectionSignalPanel'

afterEach(cleanup)
function light(direction:string,green:number,red:number):TrafficLightResponse{
  return {trafficDirection:direction,greenDurationCurrent:green,redDurationCurrent:red,yellowDuration:4} as TrafficLightResponse
}

it('shows per-direction reported seconds and never exposes signal commands',()=>{
  render(<MemoryRouter><IntersectionSignalPanel node="A" rows={[]} lights={[
    light('EASTBOUND',27,54),light('WESTBOUND',33,48)
  ]} preview={false} stale time={22}/></MemoryRouter>)
  expect(screen.queryByRole('button')).toBeNull()
  expect(screen.queryByRole('spinbutton')).toBeNull()
  expect(screen.getByText(/lần ghi nhận cuối/)).toBeTruthy()
  const east=within(screen.getByRole('row',{name:/Ngô Thời Nhiệm/}))
  expect(east.getByText('27 s')).toBeTruthy()
  expect(east.getByText('54 s')).toBeTruthy()
  expect(screen.getAllByText('—')).toHaveLength(3)
  const west=screen.getByRole('link',{name:/nhánh Tây/})
  fireEvent.click(west)
  expect(west.getAttribute('aria-current')).toBe('true')
  expect(west.closest('tr')?.textContent).toContain('48 s')
})

it('keeps the fixed plan exclusive to preview and leaves ambiguous timings blank',()=>{
  const panel=(preview:boolean)=><MemoryRouter><IntersectionSignalPanel node="M" rows={[]}
    lights={preview?[]:[light('NORTHBOUND',10,23),light('NORTHBOUND',18,23)]}
    preview={preview} stale={false}/></MemoryRouter>
  const view=render(panel(true))
  expect(screen.getAllByText('40 s')).toHaveLength(4)
  expect(screen.getAllByText('45 s')).toHaveLength(4)
  expect(screen.getByText(/phương án cố định tham khảo/)).toBeTruthy()
  view.rerender(panel(false))
  expect(screen.queryByText('40 s')).toBeNull()
  expect(screen.getByText('23 s')).toBeTruthy()
  expect(screen.getAllByText('—')).toHaveLength(10)
})

