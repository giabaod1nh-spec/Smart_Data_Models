// intersectionListStatus.ts — Distinguish empty success from API failures.

import type { IntersectionResponse } from '@/types/realtime'
import { classifyApiError, type ApiErrorKind } from './apiErrors'

export type IntersectionListStatus =
  | 'loading'
  | 'success'
  | 'empty'
  | 'unauthorized'
  | 'forbidden'
  | 'unavailable'
  | 'network_error'
  | 'error'

export function deriveIntersectionListStatus(
  isLoading: boolean,
  isError: boolean,
  error: unknown,
  data: IntersectionResponse[] | undefined,
): IntersectionListStatus {
  if (isLoading) return 'loading'
  if (isError) {
    const kind: ApiErrorKind = classifyApiError(error)
    if (kind === 'unauthorized') return 'unauthorized'
    if (kind === 'forbidden') return 'forbidden'
    if (kind === 'unavailable') return 'unavailable'
    if (kind === 'network') return 'network_error'
    return 'error'
  }
  if (!data || data.length === 0) return 'empty'
  return 'success'
}

export function intersectionListStatusMessage(status: IntersectionListStatus): string {
  switch (status) {
    case 'empty':
      return 'Orion chưa có dữ liệu giao lộ cho lượt này.'
    case 'unauthorized':
      return 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'
    case 'forbidden':
      return 'Bạn chưa có quyền xem danh sách giao lộ.'
    case 'unavailable':
      return 'Orion hoặc dịch vụ cung cấp dữ liệu tạm thời gián đoạn.'
    case 'network_error':
      return 'Không thể kết nối máy chủ. Kiểm tra Spring và cổng kết nối.'
    case 'error':
      return 'Không tải được danh sách giao lộ.'
    default:
      return ''
  }
}
