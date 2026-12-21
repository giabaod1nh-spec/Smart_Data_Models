export type Purpose = 'OFFICIAL' | 'DIAGNOSTIC' | 'OPERATIONAL_60' | 'OPERATIONAL_300'
export type Dataset = 'evaluation' | 'network' | 'intersections' | 'directions' | 'lanes' | 'movements'
export interface Publication { runId: string; resultId: string | null; revision: number; status: string; reason: string }
export interface ResearchRun { publication: Publication; metadata: Record<string, unknown> }
export interface ResearchMetric {
  value: number | string | null; unit: string; status: string; population: string
  numerator: number | null; denominator: number | null; reasons: string[]; evidence: Record<string, unknown>
}
export interface ResearchRow {
  grain: string; scopeId: string; purpose: Purpose; startTime: number; endTime: number
  populationScope: string; definitionVersion: string; resultId: string; revision: number
  metrics: Record<string, ResearchMetric>; details: Record<string, unknown>
}
export interface ResearchPage { publication: Publication; items: ResearchRow[]; page: number; hasMore: boolean }
export interface ResearchFilters { purpose: Purpose; intersectionId?: string; directionId?: string; startTime?: number; endTime?: number }
export interface ResearchComparison {
  compatible: boolean; reasons: string[]; warnings: string[]; fixed: ResearchRun; adaptive: ResearchRun
  metrics: { metric: string; unit: string; fixed: ResearchMetric; adaptive: ResearchMetric; improvementPct: number | null; reason: string }[]
  fixedCohort: Record<string, unknown>; adaptiveCohort: Record<string, unknown>
}

export function object(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}
export function at(value: unknown, ...keys: string[]): unknown {
  return keys.reduce<unknown>((current, key) => object(current)[key], value)
}
export function text(value: unknown): string { return value === null || value === undefined ? 'Unknown' : String(value) }
export function samePublication(a: Publication | undefined, b: Publication | undefined): boolean {
  return Boolean(a && b && a.runId === b.runId && a.resultId === b.resultId && a.revision === b.revision && a.status === b.status)
}
