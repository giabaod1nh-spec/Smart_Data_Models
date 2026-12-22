import { useQuery } from '@tanstack/react-query'
import { httpClient } from '@/api/httpClient'

export interface DetailControlHealth {
  status: string
  simulation_run_id: string | null
  control_mode: string | null
  demand_profile_id: string | null
}
export interface DetailScenarioCatalog {
  available: { id: string; description?: string }[]
  intersections: string[]
  demand_targets?: string[]
}

/** One independent control context, tagged by the run reported by Control API. */
export function useIntersectionControlContext(runId: string | undefined, generation: number | undefined, running: boolean) {
  return useQuery({
    queryKey: ['intersection-detail', 'control-context', runId, generation],
    enabled: Boolean(runId) && running,
    queryFn: async ({ signal }) => {
      const health = (await httpClient.get<DetailControlHealth>('/api/control/health', { signal })).data
      if (health.simulation_run_id !== runId) throw new Error('Bộ điều khiển đang kết nối với lượt mô phỏng khác.')
      if (health.status !== 'ok') throw new Error('Bộ điều khiển chưa sẵn sàng.')
      const scenarios = (await httpClient.get<DetailScenarioCatalog>('/api/control/scenario', { signal })).data
      // Fence the catalog read too: a run replacement must not enable commands for the old run.
      const after = (await httpClient.get<DetailControlHealth>('/api/control/health', { signal })).data
      if (after.simulation_run_id !== runId) throw new Error('Bộ điều khiển đã chuyển lượt khi đang tải dữ liệu.')
      if (after.status !== 'ok') throw new Error('Bộ điều khiển chưa sẵn sàng.')
      if (!Array.isArray(scenarios.available) || !Array.isArray(scenarios.intersections)) {
        throw new Error('Chưa lấy được danh sách lệnh hỗ trợ.')
      }
      return { health: after, scenarios }
    },
    staleTime: 5_000,
    refetchInterval: 5_000,
    refetchOnWindowFocus: false,
    retry: false,
  })
}
