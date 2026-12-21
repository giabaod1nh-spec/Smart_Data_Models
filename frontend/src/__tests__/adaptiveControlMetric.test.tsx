import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AdaptiveControlPage } from '@/pages/AdaptiveControlPage'

vi.mock('@/hooks/useRlAgentStatus', () => ({
  useRlAgentStatus: () => ({
    enabled: true,
    mode: 'ADAPTIVE',
    agents: [
      {
        id: 'M',
        display_id: 'Node3',
        node_label: 'Node3 (M)',
        phase: 'EW_GREEN',
        phase_elapsed: 25,
        min_green_sec: 10,
        max_green_sec: 60,
        action: 'SWITCH_TO_NEXT_PHASE',
        action_id: 1,
        queue: 14.0,
        stopped_pcu: 15.2,
        waiting: 18,
        average_speed_kmh: 26.4,
        density_pcu_per_km: 62,
        q_keep: 0.19,
        q_switch: 0.41,
        q_delta: 0.22,
        decision_reason: 'DQN chọn Chuyển pha vì Q(Chuyển) cao hơn Q(Giữ) (+0.22).',
        spillback_detected: false,
        directions: {
          North: { stopped_pcu: 4.1, waiting: 5, density_pcu_per_km: 58, speed_kmh: 25.0 },
        },
      },
    ],
    history: [
      {
        simulation_time_sec: 145,
        id: 'M',
        action: 'SWITCH_TO_NEXT_PHASE',
        action_id: 1,
        phase: 'EW_GREEN',
        reason: 'DQN chọn Chuyển pha vì Q(Chuyển) cao hơn Q(Giữ) (+0.22).',
        stopped_pcu: 15.2,
      },
    ],
    isLoading: false,
    isError: false,
    globalMetrics: {
      globalReward: 0.184,
      averageStoppedPcu: 15.2,
      averageWaitingVehicles: 12.5,
      averageSpeedKmh: 26.4,
      averageDensityPcuPerKm: 62,
    },
  }),
}))
vi.mock('@/hooks/useControlCommand', () => ({
  useSetControlMode: () => ({ isPending: false, mutateAsync: vi.fn() }),
}))

describe('AdaptiveControlPage', () => {
  it('renders live FedDQN metrics, Q-values, decision reason and history', () => {
    render(<AdaptiveControlPage />)
    expect(screen.getByText('Hàng chờ TB (PCU)')).toBeDefined()
    expect(screen.getByText(/Xe dừng TB: 12\.5 xe/)).toBeDefined()
    expect(screen.getByText('Tốc độ TB toàn mạng')).toBeDefined()
    expect(screen.getByText('Giải thích quyết định')).toBeDefined()
    expect(screen.getByText(/Q\(Giữ\) = 0\.19/)).toBeDefined()
    expect(screen.getByText(/Q\(Chuyển\) = 0\.41/)).toBeDefined()
    expect(screen.getByText('Lịch sử quyết định')).toBeDefined()
    expect(screen.getByText('t=145s')).toBeDefined()
  })
})
