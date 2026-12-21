import type { Purpose, ResearchMetric } from '@/types/research'

export const PURPOSES: Purpose[] = ['OFFICIAL', 'DIAGNOSTIC', 'OPERATIONAL_60', 'OPERATIONAL_300']
export const CONDITIONS = ['NORMAL', 'MORNING_PEAK', 'EVENING_PEAK', 'RAIN', 'ACCIDENT', 'CONSTRUCTION']
export const LABELS: Record<string, string> = {
  average_waiting_time_sec: 'Average waiting time', average_queue_spatial_length_m: 'Average queue envelope',
  average_travel_time_sec: 'Average travel time', throughput_veh_per_hour: 'Network trip throughput', completion_ratio_pct: 'Completion ratio',
  average_queued_vehicle_count: 'Queued vehicles', p95_queue_spatial_length_m: 'P95 queue envelope', maximum_queue_spatial_length_m: 'Maximum queue envelope',
  average_speed_kmh: 'All-vehicle monitored speed', stopped_vehicle_ratio_pct: 'Stopped vehicle ratio', valid_queue_coverage_pct: 'Queue coverage',
  approach_arrival_flow_veh_h: 'Approach arrival flow', stop_line_served_flow_veh_h: 'Stop-line served flow', intersection_departure_flow_veh_h: 'Intersection departure flow',
  approach_arrival_flow_pcu_h: 'Approach arrival PCU flow', stop_line_served_flow_pcu_h: 'Stop-line served PCU flow', intersection_departure_flow_pcu_h: 'Intersection departure PCU flow',
  saturation_flow_pcu_h: 'Analytical saturation flow', saturation_headway_sec: 'Saturation headway', capacity_pcu_h: 'Capacity', degree_of_saturation: 'Degree of saturation',
  model_delay_sec: 'TCCS model delay', los: 'LOS', effective_green_sec: 'Effective green', observed_residual_queue_veh: 'Observed residual queue',
  average_time_loss_sec: 'Average time loss', average_departure_delay_sec: 'Average departure delay', observed_green_service_ratio_pct: 'Observed green service',
}
export const DEFINITIONS: Record<string, string> = {
  average_waiting_time_sec: 'SUMO final waiting total / valid completed trips in the departure cohort. Unfinished trips are excluded; interpret with completion ratio. SUMO TripInfo.',
  average_travel_time_sec: 'Native arrival minus actual departure, averaged over valid completed trips in the departure cohort. Unfinished elapsed time is excluded. SUMO TripInfo.',
  average_queue_spatial_length_m: 'Time-weighted observed lane queue envelope, pooled over monitored lane-time. This is not continuous approach queue or total network queue. Project tccs-research-v1.',
  throughput_veh_per_hour: 'Eligible whole-network trip completions in the arrival window, converted to vehicles per hour. Different from monitored-boundary crossing flow. FHWA operational objective; project definition.',
  completion_ratio_pct: 'Completed requests / intended requested departure cohort × 100 at the actual cutoff. Required evidence for completed-trip selection bias.',
}
const REASONS: Record<string, string> = {
  EVALUATION_NOT_STARTED_BEFORE_CUTOFF: 'The simulation stopped before the official evaluation began.',
  EVALUATION_INTERVAL_OR_CUTOFF_INCOMPLETE: 'The configured evaluation interval is incomplete.',
  NO_COMPLETE_OBSERVED_PROTECTED_CYCLE_IN_ANALYSIS_WINDOW: 'No complete applicable signal cycle was observed in this interval.',
  SHARED_LANE_REQUIRES_QUALIFIED_MOVEMENT_PROPORTIONS_AND_CAPACITY_METHOD: 'Shared-lane demand and the applicable capacity method are not qualified.',
  RELIABLE_MOVEMENT_ARRIVAL_DEMAND_PROPORTIONS_REQUIRED: 'Reliable arrival-demand proportions for the shared lane are unavailable.',
  DERIVED_VEHICLE_PATH_RADIUS_NOT_QUALIFIED_AS_TCCS_TURN_RADIUS: 'The turning radius has not been qualified for the TCCS model.',
  F6_N_GE_AND_M_TB_STANDARD_INCONSISTENCIES_UNRESOLVED: 'The TCCS residual-queue model has unresolved unit and formula inconsistencies.',
  VALID_TCCS_MODEL_DELAY_REQUIRED: 'A valid TCCS model delay is required.',
  UNRESOLVED_CROSSINGS_IN_WINDOW: 'An unresolved crossing affects flow completeness in this interval.',
  UNRESOLVED_CROSSINGS_UNKNOWN_SCOPE_IN_WINDOW: 'An unresolved crossing may affect these boundary counts.',
  INCOMPLETE_LANE_TIME_COVERAGE: 'Some expected lane-time was not observed.',
  QUEUE_ENVELOPE_CENSORED_OR_LOWER_BOUND: 'Queue extends beyond the measurement zone; the value is a lower bound.',
}
export function reason(value: string): string { return REASONS[value] ?? value.replaceAll('_', ' ').toLowerCase().replace(/^./, s => s.toUpperCase()) }
export function formatValue(m: ResearchMetric | undefined, digits = 3): string {
  if (!m || m.value === null || m.status === 'UNAVAILABLE' || m.status === 'NOT_APPLICABLE') return 'N/A'
  return typeof m.value === 'number' ? m.value.toLocaleString('en-US', { maximumFractionDigits: digits }) : m.value
}
