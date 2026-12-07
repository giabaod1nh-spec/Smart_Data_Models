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
    expect(screen.getByText('Adaptive improves some outcomes, with a trade-off.')).toBeDefined()
    const travel = screen.getByRole('region', { name: 'Average travel time' })
    expect(within(travel).getByText('Lower is better ↓')).toBeDefined()
    expect(within(travel).getByText('Adaptive: 0.83% higher')).toBeDefined()
    expect(travel.querySelector('.research-comparison-change--worse')).toBeTruthy()
    const throughput = screen.getByRole('region', { name: 'Network trip throughput' })
    expect(within(throughput).getByText('Higher is better ↑')).toBeDefined()
    expect(within(throughput).getByText('Adaptive: 11.25% higher')).toBeDefined()
    expect(screen.getByText(/\+7.16 percentage points/)).toBeDefined()
    expect(screen.getByText(/completed 227 · unfinished 178/)).toBeDefined()
    expect(screen.getAllByText('PARTIAL')).toHaveLength(2)
  })

  it('uses contained bars without the globally positioned fixed utility class', () => {
    const { container } = render(<ResearchComparison comparison={comparison} />)
    expect(container.querySelector('.fixed')).toBeNull()
    expect(container.querySelector('.adaptive')).toBeNull()
    const throughput = screen.getByRole('region', { name: 'Network trip throughput' })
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
    expect(result.label).toBe('Adaptive: higher')
    expect(result.tone).toBe('better')
    expect(comparisonOutcome(delta('throughput_veh_per_hour', 10, 10, 0)).label).toBe('Same measured value')
  })
})
