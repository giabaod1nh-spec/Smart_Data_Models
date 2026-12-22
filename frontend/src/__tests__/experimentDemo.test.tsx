import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ResearchExperimentsPage } from '@/pages/ResearchExperimentsPage'
import { demoPairs } from '@/pages/experimentDemo'
import { researchComparison, useResearchRuns } from '@/api/researchApi'

vi.mock('@/api/researchApi', () => ({ useResearchRuns: vi.fn(), researchComparison: vi.fn() }))

it('shows all six demo pairs directly without loading published runs', () => {
  const view = render(<ResearchExperimentsPage />)
  expect(screen.queryByText('Xem số liệu giả định')).toBeNull()
  expect(screen.queryByText('Xem dữ liệu thực nghiệm')).toBeNull()
  expect(useResearchRuns).not.toHaveBeenCalled()
  expect(researchComparison).not.toHaveBeenCalled()
  expect(screen.queryByText(/Số liệu giả định/i)).toBeNull()
  expect(screen.getByText('420 giây · Seed 42')).toBeDefined()
  expect(screen.getByText('6 cặp kịch bản')).toBeDefined()
  expect(screen.queryByText(/DEMO-/)).toBeNull()
  const selects = screen.getAllByRole('combobox') as HTMLSelectElement[]
  expect(selects.map(s => s.options.length)).toEqual([6, 6])
  demoPairs.forEach((pair, index) => {
    const ids = [pair.fixed.publication.runId, pair.adaptive.publication.runId]
    fireEvent.change(selects[index % 2], { target: { value: ids[index % 2] } })
    expect(selects.map(s => s.value)).toEqual(ids)
    expect(view.container.querySelectorAll('.research-comparison-metric')).toHaveLength(5)
    for (const side of ['fixed', 'adaptive'] as const) {
      const counts = side === 'fixed' ? pair.fixedCohort : pair.adaptiveCohort
      const completed = Number(counts.completed_trips)
      expect(Number.isInteger(completed)).toBe(true)
      expect(completed + Number(counts.unfinished_trips)).toBe(counts.requested_vehicles)
      expect(completed * 100 / Number(counts.requested_vehicles)).toBe(pair.metrics[4][side].value)
    }
  })
  view.unmount()
})
