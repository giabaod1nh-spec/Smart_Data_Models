import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { IntersectionScenarioPanel } from '@/components/intersection/IntersectionScenarioPanel'
import { setScenario } from '@/api/controlApi'

vi.mock('@/api/controlApi', () => ({ setScenario: vi.fn() }))
vi.mock('@/hooks/useDetailCommand', () => ({
  useDetailCommand: () => ({ execute: (_label: string, action: () => void) => action() }),
}))

const ids = ['normal', 'morning_peak', 'evening_peak', 'rain', 'accident', 'construction']
const catalog = {
  available: ids.map(id => ({ id })), intersections: ['A', 'B', 'C', 'D', 'M'],
  demand_targets: ['A', 'B', 'C', 'D'],
}
function panel(node: string) {
  return <IntersectionScenarioPanel intersectionId={node} currentScenario="evening_peak"
    catalog={catalog} controlsReady controlMessage="" onAccepted={vi.fn()} snapshotUpdatedAt={1} />
}

afterEach(cleanup)

it('hiển thị và gửi đúng mã của sáu kịch bản cho giao lộ đã chọn', () => {
  render(panel('D'))
  expect(screen.getAllByRole('option').slice(1).map(option => option.textContent)).toEqual([
    'Bình thường', 'Cao điểm sáng', 'Cao điểm chiều', 'Mưa', 'Tai nạn', 'Thi công',
  ])
  for (const id of ids) {
    fireEvent.change(screen.getByRole('combobox'), { target: { value: id } })
    fireEvent.click(screen.getByText('Xem lại thay đổi'))
    fireEvent.click(screen.getByText('Xác nhận và áp dụng'))
    expect(setScenario).toHaveBeenLastCalledWith(id, 'D')
  }
})

it('chỉ khóa hai kịch bản cao điểm khi không có nguồn xe trực tiếp', () => {
  render(panel('M'))
  const options = screen.getAllByRole('option') as HTMLOptionElement[]
  expect(options.filter(item => item.disabled).map(item => item.value)).toEqual(ids.slice(1, 3))
})
