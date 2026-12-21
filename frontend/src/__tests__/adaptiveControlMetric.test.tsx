import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AdaptiveControlPage } from '@/pages/AdaptiveControlPage'

vi.mock('@/hooks/useRlAgentStatus', () => ({
  useRlAgentStatus: () => ({
    enabled: true, mode: 'ADAPTIVE', agents: [{ id: 'A', action: 'KEEP_CURRENT_PHASE', phase: 'NS_GREEN' }, { id: 'B', action: 'SWITCH_TO_NEXT_PHASE', phase: 'EW_YELLOW' }], isLoading: false, isError: false,
    globalMetrics: { averageWaitingVehicles: 12.5 },
  }),
}))
vi.mock('@/hooks/useControlCommand', () => ({
  useSetControlMode: () => ({ isPending: false, mutateAsync: vi.fn() }),
}))

describe('Adaptive control metric units', () => {
  it('renders the v2 waiting vehicle count with vehicle units', () => {
    render(<AdaptiveControlPage />)
    expect(screen.getByText('Giữ pha')).toBeDefined()
    expect(screen.getByText('Chuyển pha')).toBeDefined()
    expect(screen.getByText('Xanh Bắc – Nam')).toBeDefined()
    const metric = screen.getByText('Số xe đang chờ trung bình').closest('.ops-metric')
      ?? screen.getByText('Số xe đang chờ trung bình').parentElement
    expect(metric?.textContent).toContain('12,5')
    expect(metric?.textContent).toContain('xe')
    expect(screen.getByText('Giữ pha / Chuyển pha')).toBeDefined()
  })
})
