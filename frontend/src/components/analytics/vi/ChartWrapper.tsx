// ChartWrapper.tsx — Wrapper providing title, loading, empty, error states for all Recharts charts

import type React from 'react'
import { Skeleton, EmptyState, ErrorState } from '@/components/feedback/LoadingStates'
import { classifyAnalyticsError } from '@/transforms/analyticsTransforms'

interface ChartWrapperProps {
  id: string
  title: string
  subtitle?: string
  isLoading?: boolean
  isEmpty?: boolean
  error?: unknown
  onRetry?: () => void
  height?: number
  headerRight?: React.ReactNode
  children: React.ReactNode
}

export function ChartWrapper({
  id,
  title,
  subtitle,
  isLoading,
  isEmpty,
  error,
  onRetry,
  height = 200,
  headerRight,
  children,
}: ChartWrapperProps) {
  return (
    <div id={id} className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-primary)' }}>{title}</div>
          {subtitle && (
            <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>{subtitle}</div>
          )}
        </div>
        {headerRight}
      </div>

      {/* Chart area */}
      <div
        role="img"
        aria-label={`Biểu đồ: ${title}`}
        style={{ minHeight: height }}
      >
        {isLoading ? (
          <Skeleton height={height} width="100%" />
        ) : error ? (
          (() => {
            const errType = classifyAnalyticsError(error)
            if (errType === 'ANALYTICS_NOT_READY') {
              return (
                <ErrorState
                  variant="not-ready"
                  title="Dữ liệu phân tích chưa sẵn sàng"
                  message="Chưa có số liệu phân tích toàn mạng."
                />
              )
            }
            if (errType === 'ANALYTICS_DISABLED') {
              return (
                <ErrorState
                  variant="disabled"
                  title="Phân tích chưa được bật"
                  message="Bật cấu hình Analytics của Spring để truy cập số liệu."
                />
              )
            }
            return (
              <ErrorState
                variant="error"
                // eslint-disable-next-line @typescript-eslint/no-explicit-any
                message={(error as any)?.response?.data?.message ?? 'Không tải được dữ liệu biểu đồ.'}
                retryable={Boolean(onRetry)}
                onRetry={onRetry}
              />
            )
          })()
        ) : isEmpty ? (
          <EmptyState
            title="Chưa có dữ liệu"
            description="Chưa có dữ liệu phù hợp với lượt mô phỏng, kịch bản và khoảng đo đã chọn."
          />
        ) : (
          children
        )}
      </div>
    </div>
  )
}
