import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { comparisonOutcome, ResearchComparison } from '@/components/analytics/ResearchComparison'
import type { ResearchComparison as Comparison, ResearchMetric } from '@/types/research'

const metric = (value: number | null, status = 'AVAILABLE'): ResearchMetric => ({ value, status, unit: 'test', population: 'test', numerator: null, denominator: null, reasons: [], evidence: {} })
function delta(name: string, fixed: number | null, adaptive: number | null, improvementPct: number | null, status = 'AVAILABLE'): Comparison['metrics'][number] {
  return { metric: name, unit: name === 'completion_ratio_pct' ? '%' : 'test', fixed: metric(fixed, status), adaptive: metric(adaptive, status), improvementPct, reason: 'Zero baseline' }
}
const comparison: Comparison = {
  compatible: true, reasons: [], warnings: [],
  fixed: { publication: { runId: 'fixed', resultId: 'f', revision: 1, status: 'PUBLISHED', reason: '' }, metadata: {} },
  adaptive: { publication: { runId: 'adaptive', resultId: 'a', revision: 1, status: 'PUBLISHED', reason: '' }, metadata: {} },
  fixedCohort: { requested_vehicles: 405, completed_trips: 198, unfinished_trips: 207 },
  adaptiveCohort: { requested_vehicles: 405, completed_trips: 227, unfinished_trips: 178 },
  metrics: [delta('average_waiting_time_sec', 36.7986, 33.4845, 9.01),
    delta('average_queue_spatial_length_m', 1.315, .824, 37.31, 'PARTIAL'),
    delta('average_travel_time_sec', 117.703, 118.676, -.83),
    delta('throughput_veh_per_hour', 3732, 4152, 11.25),
    delta('completion_ratio_pct', 48.8889, 56.0494, 14.65)],
}

describe('Research comparison interpretation', () => {
  it('shows the direction, trade-off, partial quality and completion cohort', () => {
    render(<ResearchComparison comparison={comparison} />)
    expect(screen.getByText('Điều khiển thích ứng cải thiện một số chỉ số nhưng làm giảm hiệu quả ở các chỉ số khác.')).toBeDefined()
    const travel = screen.getByRole('region', { name: 'Thời gian hành trình trung bình' })
    expect(within(travel).getByText('Càng thấp càng tốt ↓')).toBeDefined()
    expect(within(travel).getByText('Thích ứng tăng 0,83%')).toBeDefined()
    expect(travel.querySelector('.research-comparison-change--worse')).toBeTruthy()
    const throughput = screen.getByRole('region', { name: 'Lưu lượng hoàn thành hành trình toàn mạng' })
    expect(within(throughput).getByText('Càng cao càng tốt ↑')).toBeDefined()
    expect(within(throughput).getByText('Thích ứng tăng 11,25%')).toBeDefined()
    expect(screen.getByText(/\+7,16 điểm phần trăm/)).toBeDefined()
    expect(screen.getByText(/Hoàn thành 227 · Chưa hoàn thành 178/)).toBeDefined()
    expect(screen.getAllByText('Dữ liệu một phần')).toHaveLength(2)
  })

  it('uses contained bars without the globally positioned fixed utility class', () => {
    const { container } = render(<ResearchComparison comparison={comparison} />)
    expect(container.querySelector('.fixed')).toBeNull()
    expect(container.querySelector('.adaptive')).toBeNull()
    const throughput = screen.getByRole('region', { name: 'Lưu lượng hoàn thành hành trình toàn mạng' })
    expect((throughput.querySelector('.research-comparison-fill--policy') as HTMLElement).style.width).toBe('100%')
    expect(parseFloat((throughput.querySelector('.research-comparison-fill--baseline') as HTMLElement).style.width)).toBeLessThan(100)
  })

  it('does not turn missing or invalid measurements into a winner or zero', () => {
    expect(comparisonOutcome(delta('average_waiting_time_sec', null, 2, null)).tone).toBe('neutral')
    expect(comparisonOutcome(delta('average_waiting_time_sec', Number.NaN, 2, null)).tone).toBe('neutral')
    expect(comparisonOutcome(delta('average_waiting_time_sec', 1, 2, -100, 'UNAVAILABLE')).tone).toBe('neutral')
  })

  it('handles a zero baseline without inventing a relative percentage', () => {
    const result = comparisonOutcome(delta('throughput_veh_per_hour', 0, 10, null))
    expect(result.label).toBe('Thích ứng tăng')
    expect(result.tone).toBe('better')
    expect(comparisonOutcome(delta('throughput_veh_per_hour', 10, 10, 0)).label).toBe('Hai giá trị bằng nhau')
  })
})
