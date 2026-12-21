import { useQuery } from '@tanstack/react-query'
import { httpClient } from '@/api/httpClient'
import type { ApiResponse } from '@/types/common'

export interface CurrentRun {
  simulationRunId: string
  runGeneration: number
  status: string
  lifecycleStatus?: string | null
  runtimeLiveness?: string | null
  lastHeartbeatAt?: string | null
  terminatedAt?: string | null
  terminationReason?: string | null
  projectionStatus: string
  intersections: Record<string, {
    projectionStatus: string; simulationTime?: number; lastAppliedCycle?: number
    observationId?: string; capturedAt?: string; appliedAt?: string; freshnessSeconds?: number
  }>
}

export function useCurrentRun() {
  return useQuery({
    queryKey: ['realtime', 'current-run'],
    queryFn: async ({ signal }) => (await httpClient.get<ApiResponse<CurrentRun | null>>(
      '/api/realtime/current-run', { signal })).data.data,
    staleTime: 1_000,
    refetchInterval: 2_000,
    retry: false,
  })
}
