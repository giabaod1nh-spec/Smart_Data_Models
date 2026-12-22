import type { IntersectionResponse } from '@/types/realtime'
import { trafficLabel } from '@/utils/operationsLabels'
import { DetailSection } from './DetailPrimitives'

const booleanLabel = (value: boolean | null | undefined, yes: string, no: string) => value == null ? 'Chưa có dữ liệu' : value ? yes : no

export function IntersectionConditionsPanel({ intersection }: { intersection: IntersectionResponse | null | undefined }) {
  const conditions = [
    ['Tình trạng giao thông', trafficLabel(intersection?.overallTrafficStatus)],
    ['Trạng thái suy ra từ số đo', trafficLabel(intersection?.derivedTrafficState)],
    ['Tràn hàng chờ', booleanLabel(intersection?.hasSpillback, 'Đã phát hiện', 'Chưa phát hiện')],
    ['Khu vực giữa giao lộ', booleanLabel(intersection?.isBoxBlocked, 'Bị chặn', 'Thông thoáng')],
    ['Sự cố', booleanLabel(intersection?.hasActiveIncident, 'Đang có sự cố', 'Chưa ghi nhận')],
  ]
  return <DetailSection title="Tình hình giao thông" description="Tình trạng ghi nhận tại giao lộ đang xem.">
    <dl className="id-condition-list">{conditions.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {(intersection?.probableCauseType || intersection?.affectedBy) && <p className="id-footnote">Nguyên nhân ghi nhận · {trafficLabel(intersection.probableCauseType)}{intersection.affectedBy ? ` · chịu ảnh hưởng từ ${intersection.affectedBy}` : ''}</p>}
    <details className="id-disclosure"><summary>Chẩn đoán của mô hình</summary>
      <dl className="id-condition-list"><div><dt>Dự đoán của Random Forest</dt><dd>{trafficLabel(intersection?.anomalyLabel)}</dd></div>
        <div><dt>Điểm bất thường · 1 − P(NORMAL)</dt><dd>{intersection?.anomalyScore?.toLocaleString('vi-VN', { maximumFractionDigits: 2 }) ?? '—'}</dd></div></dl>
      <p className="id-footnote">Dự đoán chỉ có khi mô hình Random Forest đã bật, tải thành công và có đủ dữ liệu. Kết quả này được trình bày riêng với số đo giao thông và đánh giá TCCS.</p>
    </details>
  </DetailSection>
}
