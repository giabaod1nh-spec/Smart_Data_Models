import {act,cleanup,fireEvent,render,screen} from '@testing-library/react'
import {afterEach,expect,it,vi} from 'vitest'
import {MemoryRouter} from 'react-router-dom'
import {TrafficMap} from '@/components/operations/TrafficMap'
import {appendFrame,pose} from '@/components/operations/useMapPlayback'
import type {LiveFrame} from '@/types/liveTraffic'

afterEach(()=>{cleanup();vi.restoreAllMocks();vi.useRealTimers()})

function make(seq:number,run='one'):LiveFrame{
  return {seq,simulationRunId:run,simulationTime:seq,vehicles:[{
    id:'v',type:'car',x:355+seq,y:350,angle:45,speed:seq===1?0:5,
    road:'-35113721#11',lane:'-35113721#11_0',lanePos:3
  }],trafficLights:[],statistics:{vehicleCount:1,averageSpeed:0,waitingVehicles:0}}
}

it('retains a bounded, ordered window for one run',()=>{
  const frames:LiveFrame[]=[]
  for(let i=0;i<155;i++)appendFrame(frames,make(i))
  expect(frames[0].simulationTime).toBe(34)
  expect(appendFrame(frames,make(154))).toBe(false)
  appendFrame(frames,make(1,'two'))
  expect(frames).toHaveLength(1)
})

it('scrubs positions and inspection values together while live frames keep arriving',()=>{
  vi.useFakeTimers()
  const translate=vi.fn(), rotate=vi.fn(), fillRect=vi.fn()
  const ctx={translate,rotate,fillRect,save:vi.fn(),restore:vi.fn(),setTransform:vi.fn(),clearRect:vi.fn()}
  vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue(ctx as unknown as CanvasRenderingContext2D)
  const initial=make(1)
  initial.vehicles[0].width=0.7
  initial.vehicles[0].length=2.2
  const frameRef={current:initial}
  const live={status:'connected' as const,frameRef,frame:frameRef.current,network:null}
  const view=render(<MemoryRouter><TrafficMap live={live} runId="one"/></MemoryRouter>)
  const tick=(n:number)=>act(()=>{frameRef.current=make(n);vi.advanceTimersByTime(110)})
  expect(translate).toHaveBeenLastCalledWith(356,380)
  expect(rotate).toHaveBeenLastCalledWith(Math.PI/4)
  expect(fillRect).toHaveBeenCalledWith(-.35,0,.7,2.2)
  tick(2)
  expect(translate).toHaveBeenLastCalledWith(357,380)
  fireEvent.change(screen.getByRole('slider'),{target:{value:'1.5'}})
  expect(translate).toHaveBeenLastCalledWith(356,380)
  fireEvent.click(screen.getByRole('checkbox',{name:'Làm mượt chuyển động'}))
  expect(translate).toHaveBeenLastCalledWith(356.5,380)
  fireEvent.change(screen.getByRole('slider'),{target:{value:'1'}})
  tick(3)
  expect(translate).toHaveBeenLastCalledWith(356,380)
  fireEvent.focus(view.container.querySelector('.map-stage a[aria-label*="Trương Định → Trần Quốc Thảo"]')!)
  expect(screen.getByRole('tooltip').textContent).toContain('1 xe dừng')
  fireEvent.click(screen.getByText('Về trực tiếp'))
  expect(screen.getByRole('tooltip').textContent).toContain('0 xe dừng')
  expect(screen.getByText('3.0 s')).toBeTruthy()
  act(()=>{vi.advanceTimersByTime(4500)})
  expect(screen.getByText('Khung cuối · mất cập nhật')).toBeTruthy()
  view.rerender(<MemoryRouter><TrafficMap live={live} runId="two"/></MemoryRouter>)
  expect(screen.getByText('Chờ SUMO')).toBeTruthy()
  expect(view.container.querySelector('canvas')).toBeNull()
})

it('uses the shortest turn and never animates jumps, missing IDs or gaps',()=>{
  const car={...make(2).vehicles[0],angle:350}
  const next={...car,x:359,angle:10}
  expect(pose(car,next,.5,1)).toEqual({x:358,y:350,angle:360})
  expect(pose(car,{...next,id:'other'},.5,1)).toBe(car)
  expect(pose(car,{...next,x:600},.5,1)).toBe(car)
  expect(pose(car,next,.5,4)).toBe(car)
  expect(pose(car,undefined,.5,1)).toBe(car)
})

it('keeps every delivered frame and removes the listener when unmounted',()=>{
  let receive:(frame:LiveFrame)=>void=()=>{}
  const stop=vi.fn()
  const live={status:'connected' as const,frameRef:{current:null},network:null,
    subscribeFrames:(fn:typeof receive)=>{receive=fn;return stop}}
  const view=render(<MemoryRouter><TrafficMap live={live}/></MemoryRouter>)
  expect(screen.getByText('Chờ SUMO')).toBeTruthy()
  expect(screen.getByText('Trương Định')).toBeTruthy()
  vi.spyOn(HTMLCanvasElement.prototype,'getContext').mockReturnValue(null)
  act(()=>{receive(make(1));receive(make(2));receive(make(3))})
  fireEvent.change(screen.getByRole('slider'),{target:{value:'2'}})
  expect(screen.getByText(/Xem lại · 2 s/)).toBeTruthy()
  view.unmount()
  expect(stop).toHaveBeenCalledOnce()
})
