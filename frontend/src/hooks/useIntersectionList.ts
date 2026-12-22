// useIntersectionList.ts — fetch list of intersections from Orion via Spring

import { useCurrentRun } from './useCurrentRun'
import { useQuery } from '@tanstack/react-query'
import { getIntersections } from '@/api/realtimeApi'
import type { IntersectionResponse } from '@/types/realtime'
import {
  deriveIntersectionListStatus,
  intersectionListStatusMessage,
  type IntersectionListStatus,
} from '@/utils/intersectionListStatus'
import { operationsError } from '@/utils/operationsLabels'

export const INTERSECTION_LIST_KEY = ['intersections'] as const

export function useIntersectionList() {
  const current = useCurrentRun()
  const query = useQuery({
    queryKey: [...INTERSECTION_LIST_KEY, current.data?.simulationRunId, current.data?.runGeneration],
    queryFn: async ({ signal }): Promise<IntersectionResponse[]> => {
      const res = await getIntersections(signal)
      return res.data ?? []
    },
    staleTime: 2_000,
    refetchInterval: 2_000,
    enabled: Boolean(current.data) && !current.isError,
    refetchOnWindowFocus: false,
    retry: (failureCount, error) => {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const status = (error as any)?.response?.status as number | undefined
      if (status === 401 || status === 403) return false
      return failureCount < 2
    },
  })

  const status: IntersectionListStatus = deriveIntersectionListStatus(
    query.isLoading,
    query.isError,
    query.error,
    query.data,
  )

  const statusMessage = current.isError ? operationsError(current.error, 'Không tải được thông tin lượt mô phỏng') : !current.data ? 'Chưa có lượt mô phỏng đang chạy' : query.isError
    ? operationsError(query.error, intersectionListStatusMessage(status))
    : intersectionListStatusMessage(status)

  return {
    ...query,
    isError: current.isError || query.isError,
    isLoading: current.isLoading || query.isLoading,
    intersections: current.data && !current.isError ? query.data : undefined,
    currentRun: current.data,
    currentRunError: current.error,
    status,
    statusMessage,
    isEmpty: status === 'empty',
    isSuccessWithData: status === 'success',
    isUnavailable: status === 'unavailable' || status === 'network_error' || status === 'error',
  }
}
