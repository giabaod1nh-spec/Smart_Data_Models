import { useQuery } from '@tanstack/react-query'
import { httpClient } from './httpClient'
import type { ApiResponse } from '@/types/common'
import { samePublication, type Dataset, type ResearchComparison, type ResearchFilters, type ResearchPage, type ResearchRun } from '@/types/research'

export async function researchRuns(): Promise<ResearchRun[]> {
  const all: ResearchRun[] = []
  for (let page = 0; page < 50; page++) {
    const response = await httpClient.get<ApiResponse<{ items: ResearchRun[]; hasMore: boolean }>>('/api/analytics/runs', { params: { page } })
    all.push(...response.data.data.items)
    if (!response.data.data.hasMore) return all
  }
  throw new Error('Run catalog exceeds the display limit. Narrow the catalog before continuing.')
}
export function useResearchRuns() {
  return useQuery({ queryKey: ['research-runs'], queryFn: researchRuns, staleTime: 15000, refetchInterval: 15000, retry: 1 })
}
export async function researchDataset(run: string, dataset: Dataset, filters: ResearchFilters): Promise<ResearchPage> {
  let result: ResearchPage | undefined
  for (let page = 0; page < 50; page++) {
    const response = await httpClient.get<ApiResponse<ResearchPage>>(`/api/analytics/runs/${encodeURIComponent(run)}/${dataset}`, { params: { ...filters, page } })
    const data = response.data.data
    if (!result) result = { ...data, items: [] }
    if (!samePublication(result.publication, data.publication)) throw new Error('Gold publication changed. Refresh the selected run.')
    result.items.push(...data.items)
    result.hasMore = data.hasMore
    if (!data.hasMore) return result
  }
  throw new Error('Too many analytical windows. Select a narrower time range.')
}
export function useResearchDataset(run: string, dataset: Dataset, filters: ResearchFilters, enabled = true) {
  return useQuery({ queryKey: ['research', run, dataset, filters], queryFn: () => researchDataset(run, dataset, filters), enabled: Boolean(run) && enabled, staleTime: 15000, refetchInterval: 15000, retry: 1 })
}
export function useResearchComparison(fixed: string, adaptive: string) {
  return useQuery({ queryKey: ['research-comparison', fixed, adaptive], queryFn: async () => {
    const response = await httpClient.get<ApiResponse<ResearchComparison>>('/api/analytics/compare', { params: { fixedRunId: fixed, adaptiveRunId: adaptive } })
    return response.data.data
  }, enabled: Boolean(fixed && adaptive), staleTime: 15000, refetchInterval: 15000, retry: 1 })
}
