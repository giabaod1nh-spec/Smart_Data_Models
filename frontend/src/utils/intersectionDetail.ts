import type { IntersectionResponse, RealtimeIntersectionResponse, TrafficLightResponse, VehicleSensorResponse } from '@/types/realtime'
import { arrivalFlowPcuPerHour, normalizeCardinalDirection } from '@/transforms/realtimeTransforms'

export interface ApproachRow {
  id: string
  direction: string
  sensor: VehicleSensorResponse | null
  signals: TrafficLightResponse[]
}

/** References are the current intersection's topology; missing sensors keep a row. */
export function buildApproachRows(
  intersection: IntersectionResponse | null | undefined,
  sensors: VehicleSensorResponse[],
  lights: TrafficLightResponse[],
): ApproachRow[] {
  const ids = [...new Set([
    ...(intersection?.refVehicleSensors ?? []),
    ...sensors.flatMap(sensor => sensor.id ? [sensor.id] : []),
  ])]
  return ids.map(id => {
    const sensor = sensors.find(item => item.id === id) ?? null
    const direction = normalizeCardinalDirection(sensor?.trafficDirection ?? id.split(':').at(-1))
    const signals = lights.filter(light => sensor?.refTrafficLight
      ? light.id === sensor.refTrafficLight
      : normalizeCardinalDirection(light.trafficDirection) === direction)
    return { id, direction, sensor, signals }
  })
}

export function finiteNumber(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

/** Preserve the previous page's sum of directional queue lengths; never fill gaps with zero. */
export function spatialQueueTotal(rows: ApproachRow[]): number | null {
  if (!rows.length || rows.some(row => !finiteNumber(row.sensor?.queueLength))) return null
  return rows.reduce((sum, row) => sum + row.sensor!.queueLength!, 0)
}

export function detailScope(runId: string | null | undefined, generation: number | null | undefined, id: string) {
  return `${runId ?? 'idle'}:${generation ?? 'unknown'}:${id}`
}

export interface DetailSample {
  observationId: string
  cycle: number
  simulationTime: number
  vehicles: number | null
  arrivalFlow: number | null
  queues: Record<string, number | null>
}
export interface DetailHistory { scope: string; samples: DetailSample[] }
export const DETAIL_HISTORY_LIMIT = 120

/** Store only actually received observations, without synthetic timestamps or interpolation. */
export function recordDetailObservation(
  history: DetailHistory,
  scope: string,
  data: RealtimeIntersectionResponse | undefined,
): DetailHistory {
  const base = history.scope === scope ? history : { scope, samples: [] }
  const meta = data?.metadata
  const intersection = data?.intersection
  if (!meta || !intersection?.id || meta.consistent !== true || !meta.observationId
      || !finiteNumber(meta.simulationTime) || !finiteNumber(meta.cycleSequence)
      || detailScope(meta.simulationRunId, meta.runGeneration, intersection.id) !== scope) return base
  const last = base.samples.at(-1)
  if (base.samples.some(sample => sample.observationId === meta.observationId)
      || (last && (meta.cycleSequence <= last.cycle || meta.simulationTime <= last.simulationTime))) return base
  const rows = buildApproachRows(intersection, data?.vehicleSensors ?? [], data?.trafficLights ?? [])
  const sample: DetailSample = {
    observationId: meta.observationId,
    cycle: meta.cycleSequence,
    simulationTime: meta.simulationTime,
    vehicles: finiteNumber(intersection.totalVehicleCount) ? intersection.totalVehicleCount : null,
    arrivalFlow: rows.length && rows.every(row => finiteNumber(row.sensor?.arrivalRatePcuPerSec))
      ? arrivalFlowPcuPerHour(data?.vehicleSensors ?? []) : null,
    queues: Object.fromEntries(rows.map(row => [row.id,
      finiteNumber(row.sensor?.queueLength) ? row.sensor.queueLength : null])),
  }
  return { scope, samples: [...base.samples, sample].slice(-DETAIL_HISTORY_LIMIT) }
}

export function snapshotCaptureAge(
  reportedAge: number | null | undefined,
  capturedAt: string | null | undefined,
  dataUpdatedAt: number,
  now: number,
): number | null {
  if (finiteNumber(reportedAge) && dataUpdatedAt > 0) {
    return Math.max(0, reportedAge) + Math.max(0, now - dataUpdatedAt) / 1000
  }
  const captured = capturedAt ? Date.parse(capturedAt) : NaN
  return Number.isFinite(captured) ? Math.max(0, now - captured) / 1000 : null
}
