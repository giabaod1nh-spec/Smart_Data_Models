import { apiErrorMessage } from './apiErrors'
import { viText } from '@/components/analytics/vi/presentation'
import { intersectionKey, intersectionName } from './trafficPresentation'

const errorLabels: Record<string, string> = {
  'Session is not authenticated. Sign in again.': 'Phiên đăng nhập chưa được xác thực. Vui lòng đăng nhập lại.',
  'Your account is not authorized for this data.': 'Tài khoản của bạn chưa có quyền xem dữ liệu này.',
  'Backend connection failed.': 'Không kết nối được máy chủ.',
  'Network Error': 'Lỗi kết nối mạng.',
  'Control API request timed out': 'Đã hết thời gian chờ phản hồi từ bộ điều khiển.',
}

export function operationsError(error: unknown, fallback: string, detail?: string) {
  const message = detail ?? apiErrorMessage(error, fallback)
  return errorLabels[message] ?? message
}

const labels: Record<string, string> = {
  CONNECTING: 'Đang kết nối', CONNECTED: 'Đã kết nối', DISCONNECTED: 'Mất kết nối', ERROR: 'Lỗi',
  APPLIED: 'Đã cập nhật', PENDING: 'Chờ cập nhật', FAILED: 'Cập nhật thất bại', UNKNOWN: 'Chưa xác định',
  LIGHT: 'Thưa xe', MODERATE: 'Vừa phải', HEAVY: 'Đông xe', LOW: 'Thấp', MEDIUM: 'Trung bình', HIGH: 'Cao',
  STABLE: 'Ổn định', DOWNSTREAM_BLOCKAGE: 'Tắc nghẽn phía sau giao lộ',
  DOWNSTREAM_RESTRICTION: 'Hạn chế lưu thông phía sau giao lộ', FREE_FLOW: 'Thông thoáng', SMOOTH: 'Thông thoáng', BUSY: 'Đông xe', CONGESTED: 'Ùn tắc',
  CRITICAL: 'Nghiêm trọng', SEVERE: 'Ùn tắc nghiêm trọng', BLOCKED: 'Bị chặn', ANOMALY: 'Bất thường',
  NS_GREEN: 'Xanh Bắc – Nam', NS_YELLOW: 'Vàng Bắc – Nam', EW_GREEN: 'Xanh Đông – Tây',
  EW_YELLOW: 'Vàng Đông – Tây', ALL_RED: 'Đỏ tất cả các hướng',
  KEEP: 'Giữ pha', KEEP_CURRENT_PHASE: 'Giữ pha', SWITCH: 'Chuyển pha', SWITCH_TO_NEXT_PHASE: 'Chuyển pha',
  PEAK: 'Cao điểm', OVERSATURATED: 'Quá bão hòa', HEAVY_TRAFFIC: 'Cao điểm', HEAVY_RAIN: 'Mưa lớn',
  INCIDENT: 'Sự cố', EMERGENCY: 'Khẩn cấp', BLOCKED_INTERSECTION: 'Tắc trong giao lộ', SPILLBACK: 'Tràn hàng chờ',
}

export function trafficLabel(code?: string | null): string {
  if (!code) return '—'
  const key = code.toUpperCase()
  const translated = labels[key] ?? viText(key)
  return translated === key ? viText(code) : translated
}

export function junctionLabel(id?: string | null, name?: string | null) {
  const key = intersectionKey(id)
  const street = intersectionName(id, name)
  const label = 'Giao lộ ' + key
  return !key || intersectionKey(street) === key ? street.replace(/^Intersection /, 'Giao lộ ') : label + ' · ' + street
}

export function approachLabel(node: string, direction: string) {
  return 'Giao lộ ' + node + ' · Hướng ' + trafficLabel(direction)
}

export function stopLaneLabel(id?: string) {
  const index = id?.match(/_(\d+)$/)
  return index ? 'Làn ' + (Number(index[1]) + 1) : id || '—'
}