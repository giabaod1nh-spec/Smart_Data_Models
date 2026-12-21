import type { Purpose, ResearchMetric } from '@/types/research'

export const PURPOSES: Purpose[] = ['OFFICIAL', 'DIAGNOSTIC', 'OPERATIONAL_60', 'OPERATIONAL_300']
export const CONDITIONS = ['NORMAL', 'MORNING_PEAK', 'EVENING_PEAK', 'RAIN', 'ACCIDENT', 'CONSTRUCTION']
export const LABELS: Record<string, string> = {
  average_density_veh_km_lane: 'Mật độ xe trung bình',
  time_weighted_speed_kmh: 'Vận tốc dòng xe',
  critical_lane_loss_sec: 'Tổn thất trung bình cao nhất theo làn',
  average_waiting_time_sec: 'Thời gian chờ trung bình', average_queue_spatial_length_m: 'Chiều dài hàng chờ trung bình',
  average_travel_time_sec: 'Thời gian hành trình trung bình', throughput_veh_per_hour: 'Lưu lượng hoàn thành hành trình toàn mạng', completion_ratio_pct: 'Tỷ lệ hoàn thành hành trình',
  average_queued_vehicle_count: 'Số xe trong hàng chờ trung bình', p95_queue_spatial_length_m: 'Chiều dài hàng chờ phân vị 95', maximum_queue_spatial_length_m: 'Chiều dài hàng chờ lớn nhất',
  average_speed_kmh: 'Tốc độ trung bình trong vùng đo', stopped_vehicle_ratio_pct: 'Tỷ lệ xe dừng', valid_queue_coverage_pct: 'Độ bao phủ dữ liệu hàng chờ',
  approach_arrival_flow_veh_h: 'Lưu lượng xe đến nút', stop_line_served_flow_veh_h: 'Lưu lượng xe qua vạch dừng', intersection_departure_flow_veh_h: 'Lưu lượng xe rời nút',
  approach_arrival_flow_pcu_h: 'Lưu lượng đến quy đổi', stop_line_served_flow_pcu_h: 'Lưu lượng qua vạch dừng quy đổi', intersection_departure_flow_pcu_h: 'Lưu lượng rời nút quy đổi',
  saturation_flow_pcu_h: 'Dòng bão hòa tính toán', saturation_headway_sec: 'Giãn cách thời gian bão hòa', capacity_pcu_h: 'Năng lực thông hành', degree_of_saturation: 'Mức độ bão hòa',
  model_delay_sec: 'Độ trễ theo mô hình TCCS', los: 'Mức phục vụ (LOS)', effective_green_sec: 'Thời gian xanh hữu hiệu', observed_residual_queue_veh: 'Số xe còn tồn trong hàng chờ',
  average_time_loss_sec: 'Thời gian tổn thất trung bình', average_departure_delay_sec: 'Độ trễ khởi hành trung bình', observed_green_service_ratio_pct: 'Tỷ lệ phục vụ trong thời gian xanh',
}
export const DEFINITIONS: Record<string, string> = {
  average_waiting_time_sec: 'Tổng thời gian chờ cuối lượt chạy chia cho số hành trình hoàn thành hợp lệ trong nhóm khởi hành. Loại trừ hành trình chưa hoàn thành; cần đọc cùng tỷ lệ hoàn thành. Nguồn: SUMO TripInfo.',
  average_travel_time_sec: 'Trung bình thời điểm đến trừ thời điểm khởi hành thực tế của các hành trình hoàn thành hợp lệ. Không tính thời gian của hành trình chưa hoàn thành. Nguồn: SUMO TripInfo.',
  average_queue_spatial_length_m: 'Chiều dài hàng chờ quan sát được, tổng hợp có trọng số theo thời gian trên các làn được theo dõi. Phạm vi là vùng đo, không đại diện tổng hàng chờ toàn mạng. Định nghĩa: tccs-research-v1.',
  throughput_veh_per_hour: 'Số hành trình hoàn thành hợp lệ trên toàn mạng trong khoảng đến, quy đổi ra xe/giờ. Chỉ số này có phạm vi khác lưu lượng qua ranh giới vùng đo.',
  completion_ratio_pct: 'Số yêu cầu đã hoàn thành chia cho tổng yêu cầu khởi hành dự kiến, nhân 100 tại thời điểm chốt thực tế. Cần dùng để đánh giá ảnh hưởng của việc chỉ tính hành trình hoàn thành.',
}
const REASONS: Record<string, string> = {
  NO_VALID_SAMPLES: 'Chưa có mẫu đo hợp lệ.',
  EXACT_DISTRIBUTION_BUDGET_EXCEEDED: 'Số mẫu vượt giới hạn xử lý phân phối chính xác.',
  UNMATCHED_APPROACH_ENTRIES: 'Một số xe qua vạch thiếu điểm vào vùng đo.',
  NO_MATCHED_APPROACH_ENTRIES: 'Chưa có lượt xe đủ dữ liệu từ điểm vào đến vạch dừng.',
  INCOMPLETE_PHYSICAL_LINK_TIME_COVERAGE: 'Thiếu thời gian quan sát trên các liên kết tín hiệu.',
  RESIDUAL_QUEUE_IS_CENSORED_OR_LOWER_BOUND: 'Hàng chờ cuối xanh có thể vượt vùng đo.',
  F6_NEW_RUN_REQUIRED: 'Bản kết quả đang xem chưa có F.6. Kiểm tra trạng thái Gold Analytics và chờ công bố lại. Lượt cũ thiếu dữ liệu đầu vào cần một lượt đo mới.',
  F6_INVALID_INPUT: 'Cần số chu kỳ nguyên dương, mức bão hòa và lượng xe hợp lệ để tính hàng chờ F.6.',
  NONPERIODIC_ADAPTIVE_SERVICE_NO_APPLICABLE_FIXED_CYCLE: 'Điều khiển thích ứng hoặc thay đổi chế độ, chưa có chu kỳ cố định phù hợp.',
  ENGINEERING_PROFILE_NETWORK_TOPOLOGY_MISMATCH: 'Thông số kỹ thuật chưa khớp mạng đường của lượt này.',
  TCCS_FIG38_DOES_NOT_COVER_UTURN_MOVEMENTS: 'Hình 38 không áp dụng cho hướng quay đầu.',
  TANGENT_INSCRIBED_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN: 'Bán kính cung rẽ ngoài miền áp dụng Hình 38.',
  ASYMMETRIC_NON_CIRCULAR_TURN_EXCEEDS_SYMMETRY_GATE: 'Hướng rẽ không đủ đối xứng để xác định bán kính.',
  INSCRIBED_ARC_EXCEEDS_TRAJECTORY_AGREEMENT_GATE: 'Cung rẽ ước tính chưa khớp quỹ đạo.',
  INSUFFICIENT_INTERNAL_POLYLINE_GEOMETRY: 'Thiếu dữ liệu hình học tại nút để xác định bán kính rẽ.',
  ESTIMATED_INTERNAL_CENTERLINE_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN: 'Bán kính đường tâm ngoài miền áp dụng Hình 38.',
  SYNTHETIC_SUMO_INTERNAL_CENTERLINE_NOT_QUALIFIED_AS_TCCS_VEHICLE_TURNING_RADIUS: 'Chưa xác định bán kính rẽ hợp lệ từ hình học mô phỏng.',
  F5_QUALIFIED_LANE_REQUIRED: 'Cần làn riêng có hướng đi được bảo vệ và năng lực thông hành hợp lệ.',
  F5_INVALID_FLOW_OR_TIMING: 'Thiếu thời gian chu kỳ, thời gian xanh hoặc lưu lượng hợp lệ.',
  F5_OUTSIDE_DOMAIN: 'Cần lưu lượng đến nhỏ hơn dòng bão hòa và tỷ lệ xanh hữu hiệu nằm giữa 0 và 1.',
  F5_FULL_PERIOD_REQUIRED: 'Khoảng đo phải bao phủ trọn các chu kỳ được xác nhận và đủ các lần kết thúc xanh.',
  F5_NO_ARRIVAL: 'Chưa đo được lưu lượng đến dương trên làn.',
  F5_UNRESOLVED_BALANCE: 'Chưa đối chiếu được số xe vào, ra và còn trên làn.',
  F5_MISSING_INVENTORY: 'Thiếu số xe theo loại tại đầu hoặc cuối khoảng đo.',
  F5_MISSING_PCU: 'Chưa xác định được hệ số quy đổi loại xe.',
  F5_INCOMPLETE_RESIDUAL: 'Hàng chờ cuối xanh thiếu mẫu, vượt vùng đo hoặc lệch chu kỳ.',
  F5_INCOMPLETE_LANE_SET: 'Chưa đủ độ trễ cho tất cả các làn tại vị trí này.',
  SHARED_LANE_MOVEMENT_DEMAND_AND_F3_CAPACITY_METHOD_REQUIRED: 'Làn dùng chung thiếu tỷ lệ nhu cầu theo hướng rẽ.',
  F3_PERMISSIVE_OR_PARTIALLY_PROTECTED_BRANCH_REQUIRED: 'Cần tính riêng thời gian phục vụ cho hướng phải nhường đường.',
  SCENARIO_ADJUSTED_CAPACITY_METHOD_UNQUALIFIED_GEOMETRY_S_IS_REFERENCE_ONLY: 'Chưa xác nhận năng lực thông hành trong điều kiện này.',
  MIXED_QUEUE_MEASUREMENT_METHODS: 'Dữ liệu sử dụng nhiều phương pháp đo hàng chờ.',
  MISSING_COMPLETED_TRIP_MEASUREMENT: 'Thiếu số đo của một số hành trình đã hoàn thành.',
  REQUEST_FINAL_OUTCOME_MISSING: 'Thiếu kết quả cuối cùng của một số yêu cầu khởi hành.',
  REQUEST_POPULATION_CANNOT_BE_RECONCILED: 'Chưa đối chiếu được đầy đủ nhóm yêu cầu khởi hành.',
  COHORT_CONTAINS_TELEPORTED_VEHICLES: 'Nhóm xe có phương tiện được SUMO dịch chuyển tự động.',
  DESIGN_SPEED_CATEGORY_AND_VEHICLE_CLASS_PROFILE_UNRESOLVED: 'Chưa xác định đủ nhóm tốc độ thiết kế và cấu hình loại xe.',
  SATURATED_DISCHARGE_SELECTION_METHOD_NOT_DEFINED: 'Chưa xác định phương pháp chọn dòng xe thoát bão hòa.',
  APPLICABLE_PROTECTED_MOVEMENT_AND_COMPLETE_CYCLE_NOT_ESTABLISHED: 'Chưa xác định hướng được bảo vệ phù hợp và chu kỳ đầy đủ.',
  VALID_SATURATION_FLOW_AND_EFFECTIVE_GREEN_REQUIRED: 'Cần dòng bão hòa và thời gian xanh hữu hiệu hợp lệ.',
  EVALUATION_NOT_STARTED_BEFORE_CUTOFF: 'Mô phỏng dừng trước khi bắt đầu đánh giá chính thức.',
  EVALUATION_INTERVAL_OR_CUTOFF_INCOMPLETE: 'Khoảng đánh giá đã cấu hình chưa hoàn tất.',
  NO_COMPLETE_OBSERVED_PROTECTED_CYCLE_IN_ANALYSIS_WINDOW: 'Chưa quan sát đủ một chu kỳ tín hiệu phù hợp trong khoảng này.',
  SHARED_LANE_REQUIRES_QUALIFIED_MOVEMENT_PROPORTIONS_AND_CAPACITY_METHOD: 'Nhu cầu trên làn dùng chung và phương pháp tính năng lực thông hành chưa đủ điều kiện.',
  RELIABLE_MOVEMENT_ARRIVAL_DEMAND_PROPORTIONS_REQUIRED: 'Chưa có tỷ lệ nhu cầu đến đáng tin cậy cho làn dùng chung.',
  DERIVED_VEHICLE_PATH_RADIUS_NOT_QUALIFIED_AS_TCCS_TURN_RADIUS: 'Bán kính rẽ chưa được xác nhận phù hợp với mô hình TCCS.',
  F6_N_GE_AND_M_TB_STANDARD_INCONSISTENCIES_UNRESOLVED: 'Mô hình hàng chờ tồn theo TCCS còn điểm chưa thống nhất về đơn vị và công thức.',
  VALID_TCCS_MODEL_DELAY_REQUIRED: 'Cần có độ trễ hợp lệ theo mô hình TCCS.',
  UNRESOLVED_CROSSINGS_IN_WINDOW: 'Lượt qua vạch chưa xác định ảnh hưởng tính đầy đủ của lưu lượng trong khoảng này.',
  UNRESOLVED_CROSSINGS_UNKNOWN_SCOPE_IN_WINDOW: 'Lượt qua vạch chưa xác định có thể ảnh hưởng số đếm tại ranh giới đo.',
  INCOMPLETE_LANE_TIME_COVERAGE: 'Thiếu một phần thời gian quan sát trên làn.',
  INCOMPLETE_MONITORED_SAMPLE_TIME_COVERAGE: 'Một phần khoảng thời gian theo dõi không có mẫu.',
  MISSING_VEHICLE_SPEED_MEASUREMENTS: 'Một số xe thiếu mẫu vận tốc.',
  UNKNOWN_VEHICLE_CLASS_OR_DESIGN_SPEED_SCOPE: 'Chưa xác định loại xe hoặc nhóm vận tốc để quy đổi.',
  QUEUE_ENVELOPE_CENSORED_OR_LOWER_BOUND: 'Hàng chờ vượt vùng đo; giá trị hiển thị là giới hạn dưới.',
}
export function reason(value: string): string {
  const [code, ...details] = value.split(':')
  const label = REASONS[value] ?? DISPLAY[value] ?? REASONS[code] ?? DISPLAY[code]
  return label ? `${label}${details.length ? ` · ${details.join(':')}` : ''}` : `Mã nguyên nhân: ${value}`
}
export function formatValue(m: ResearchMetric | undefined, digits = 3): string {
  if (!m || m.value === null || m.status === 'UNAVAILABLE' || m.status === 'NOT_APPLICABLE') return '—'
  return typeof m.value === 'number' ? m.value.toLocaleString('vi-VN', { maximumFractionDigits: digits }) : viText(m.value)
}

const DISPLAY: Record<string, string> = {
  PEAK: 'Cao điểm', OVERSATURATED: 'Quá bão hòa',
  WARMUP_IN_PROGRESS: 'Đang trong giai đoạn khởi động',
  LANE_SEGMENT: 'Đoạn làn được theo dõi', MONITORED_LANE_TIME_POOLED_MEAN: 'Tổng hợp theo thời gian và làn được theo dõi',
  CONTROLLED_BOUNDARIES_AND_PHYSICAL_SIGNAL_LINKS: 'Ranh giới kiểm soát và liên kết tín hiệu vật lý',
  ALL_SOURCE_ROLES: 'Tất cả nhóm nguồn', RUNTIME_DEMAND: 'Nhóm xe theo nhu cầu mô phỏng',
  OFFICIAL: 'Đánh giá chính thức', DIAGNOSTIC: 'Chẩn đoán', OPERATIONAL_60: 'Vận hành · 60 giây', OPERATIONAL_300: 'Vận hành · 300 giây',
  NORMAL: 'Bình thường', MORNING_PEAK: 'Cao điểm sáng', EVENING_PEAK: 'Cao điểm chiều', RAIN: 'Mưa', ACCIDENT: 'Tai nạn', CONSTRUCTION: 'Thi công',
  FIXED_TIME: 'Chu kỳ cố định', PENDING_FINALIZATION: 'Chờ chốt kết quả',
  STOPPED_BEFORE_PLANNED_COMPLETION: 'Đã dừng trước thời điểm dự kiến',
  RUN_STOPPED_BEFORE_PLANNED_COMPLETION: 'Mô phỏng dừng trước thời điểm dự kiến.',
  FINAL_TRIPINFO_AND_TERMINAL_COHORT_NOT_AVAILABLE: 'Chưa có số liệu hành trình và số xe tại thời điểm chốt.',
  RUN_STILL_RUNNING_OR_TERMINAL_DATA_INCOMPLETE: 'Mô phỏng đang chạy hoặc chưa đủ dữ liệu cuối lượt.',
  COMPLETED_DEPARTURE_COHORT: 'Các xe đã hoàn thành hành trình trong nhóm khởi hành được xét',
  NETWORK_ELIGIBLE_COMPLETIONS_IN_ARRIVAL_WINDOW: 'Các xe đủ điều kiện đã đến đích trong khoảng đo trên toàn mạng',
  INTENDED_DEPARTURE_COHORT: 'Nhóm xe dự kiến khởi hành',
  FIXED: 'Chu kỳ cố định', ADAPTIVE: 'Thích ứng', RUNNING: 'Đang chạy', STOPPED: 'Đã dừng', COMPLETE: 'Đã hoàn thành', INCOMPLETE: 'Chưa hoàn tất',
  AVAILABLE: 'Có dữ liệu', PARTIAL: 'Dữ liệu một phần', UNAVAILABLE: 'Chưa có dữ liệu', NOT_APPLICABLE: 'Không áp dụng', PUBLISHED: 'Đã công bố',
  WRITING: 'Đang tổng hợp kết quả', MATERIALIZING: 'Đang tổng hợp dữ liệu', WARMING_UP: 'Đang khởi động', WAITING: 'Đang chờ',
  WAITING_FOR_RUN_COMPLETION: 'Chờ kết thúc mô phỏng', WAITING_FOR_SILVER: 'Chờ dữ liệu Silver', WAITING_FOR_WINDOW: 'Chờ kết thúc khoảng đo',
  WAITING_FOR_MATERIALIZATION: 'Chờ tổng hợp dữ liệu', RETRYABLE_FAILURE: 'Đang chờ thử lại', PERMANENT_FAILURE: 'Không thể công bố',
  INELIGIBLE: 'Chưa đủ điều kiện', REVOKED: 'Đã thu hồi', INVALIDATED: 'Không còn hợp lệ', NOT_MATERIALIZED: 'Chưa tổng hợp',
  PROVISIONAL: 'Tạm thời', INTERRUPTED_PREFIX: 'Dữ liệu trước gián đoạn', STOPPED_FINAL: 'Đã chốt sau khi dừng', FINAL: 'Đã chốt',
  North: 'Bắc', South: 'Nam', East: 'Đông', West: 'Tây', NORTH: 'Bắc', SOUTH: 'Nam', EAST: 'Đông', WEST: 'Tây',
  N: 'Bắc', S: 'Nam', E: 'Đông', W: 'Tây', left: 'Rẽ trái', right: 'Rẽ phải', straight: 'Đi thẳng', uturn: 'Quay đầu',
  motorcycle: 'Xe máy', motorbike: 'Xe máy', car: 'Ô tô con', passenger: 'Ô tô con', bus: 'Xe buýt', truck: 'Xe tải', bicycle: 'Xe đạp',
  ambulance: 'Xe cứu thương', firetruck: 'Xe cứu hỏa', police: 'Xe cảnh sát', container: 'Xe container', other: 'Khác', unknown: 'Chưa xác định',
  protected_green_sec: 'Xanh bảo vệ (liên kết·giây)', permissive_green_sec: 'Xanh cho phép (liên kết·giây)', red_sec: 'Đèn đỏ (liên kết·giây)', yellow_sec: 'Đèn vàng (liên kết·giây)',
  requested_vehicles: 'Số xe yêu cầu', inserted_vehicles: 'Số xe đã vào mạng', completed_trips: 'Hành trình hoàn thành', unfinished_trips: 'Hành trình chưa hoàn thành', pending_requests: 'Yêu cầu đang chờ',
  lane_id: 'Mã làn', outgoing_lane_id: 'Mã làn ra', movement_direction: 'Hướng rẽ', shared_lane: 'Làn dùng chung', lane_width_m: 'Bề rộng làn (m)', lane_width_source: 'Nguồn bề rộng làn',
  design_speed_category: 'Nhóm tốc độ thiết kế', gradient_pct: 'Độ dốc (%)', gradient_source: 'Nguồn độ dốc', turning_radius_m: 'Bán kính rẽ (m)',
  f_b: 'Hệ số bề rộng (f_b)', f_r: 'Hệ số rẽ (f_r)', f_d: 'Hệ số độ dốc (f_d)', saturation_headway_sec: 'Giãn cách bão hòa (giây)',
}
export function viText(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'Có' : 'Không'
  return DISPLAY[String(value)] ?? String(value)
}
export function viScope(value: string): string { return value.split('/').map(viText).join(' / ') }
export function viUnit(value: string): string {
  return ({'s/completed vehicle': 'giây/xe hoàn thành hành trình', 's/inserted vehicle': 'giây/xe đã vào mạng', 's/vehicle': 'giây/xe', 'veh/km/lane': 'xe/km/làn', 'veh': 'xe', 'veh/h': 'xe/giờ', 'veh/hour': 'xe/giờ', 'PCU/h': 'PCU/giờ', 'pcu/h': 'PCU/giờ', 's': 'giây', 'sec': 'giây', 's/veh': 'giây/xe', 'm/monitored lane': 'm/làn theo dõi'} as Record<string, string>)[value] ?? value
}
