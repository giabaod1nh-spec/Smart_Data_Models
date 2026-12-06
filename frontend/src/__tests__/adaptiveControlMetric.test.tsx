import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AdaptiveControlPage } from '@/pages/AdaptiveControlPage'

vi.mock('@/hooks/useRlAgentStatus', () => ({
  useRlAgentStatus: () => ({
    enabled: true, mode: 'ADAPTIVE', agents: [], isLoading: false, isError: false,
    globalMetrics: { averageWaitingVehicles: 12.5 },
  }),
}))
vi.mock('@/hooks/useControlCommand', () => ({
  useSetControlMode: () => ({ isPending: false, mutateAsync: vi.fn() }),
}))

describe('Adaptive control metric units', () => {
  it('renders the v2 waiting vehicle count with vehicle units', () => {
    render(<AdaptiveControlPage />)
    const metric = screen.getByText('Average waiting vehicles').closest('.metric-strip-item')
      ?? screen.getByText('Average waiting vehicles').parentElement
    expect(metric?.textContent).toContain('12.5')
    expect(metric?.textContent).toContain('veh')
    expect(screen.getByText('KEEP / SWITCH')).toBeDefined()
  })
})
