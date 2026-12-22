import { useState } from 'react'
import { setScenario } from '@/api/controlApi'
import { trafficLabel } from '@/utils/operationsLabels'
import { useDetailCommand } from '@/hooks/useDetailCommand'
import type { DetailScenarioCatalog } from '@/hooks/useIntersectionControlContext'
import { DetailConfirmDialog, DetailSection } from './DetailPrimitives'

export function IntersectionScenarioPanel({ intersectionId, currentScenario, catalog, controlsReady, controlMessage, onAccepted, snapshotUpdatedAt }: {
  intersectionId: string; currentScenario: string | null
  catalog: DetailScenarioCatalog | undefined; controlsReady: boolean; controlMessage: string; onAccepted: () => void
  snapshotUpdatedAt: number
}) {
  const [selected, setSelected] = useState('')
  const [confirming, setConfirming] = useState(false)
  const command = useDetailCommand(onAccepted, { scenario: { value: currentScenario, updatedAt: snapshotUpdatedAt } })
  const options = [...new Map((catalog?.available ?? []).filter(item => typeof item.id === 'string').map(item => [item.id, item])).values()]
  const target = intersectionId.replace('urn:ngsi-ld:Intersection:', '')
  const hasSource = catalog?.demand_targets?.includes(target) ?? true
  const isPeak = (id: string) => ['morning_peak', 'evening_peak', 'peak', 'oversaturated'].includes(id)
  const supported = options.some(item => item.id === selected && (hasSource || !isPeak(item.id)))
  const isDemand = hasSource && (selected === 'normal' || isPeak(selected))
  const disabled = !controlsReady || command.pending
  const scope = isDemand
    ? `Điều chỉnh nguồn xe đến giao lộ ${target}. Xe có thể tiếp tục đi qua các giao lộ khác.`
    : `Áp dụng tại giao lộ ${target}. Các đoạn đường phía sau giao lộ cũng có thể chịu ảnh hưởng.`

  return <DetailSection title="Điều chỉnh kịch bản" description="Chọn kịch bản mà bộ điều khiển hiện hỗ trợ.">
    <p className="id-control-status" role="status">{controlsReady ? 'Đã kết nối bộ điều khiển và xác nhận lượt mô phỏng' : controlMessage}</p>
    <div className="id-scenario-context"><div><span>Kịch bản ghi nhận</span><strong>{currentScenario ? trafficLabel(currentScenario) : 'Chưa có dữ liệu'}</strong></div>
      <div><span>Phạm vi áp dụng</span><strong>Giao lộ {target}</strong></div></div>
    <div className="id-scenario-form"><label>Kịch bản áp dụng<select aria-label="Kịch bản áp dụng" value={selected} onChange={event => setSelected(event.target.value)} disabled={disabled || !options.length}>
      <option value="">Chọn kịch bản</option>{options.map(item => <option key={item.id} value={item.id} disabled={!hasSource && isPeak(item.id)}>{trafficLabel(item.id)}</option>)}
    </select></label><button className="id-button id-button-primary" disabled={disabled || !supported} onClick={() => setConfirming(true)}>Xem lại thay đổi</button></div>
    {!hasSource && <p className="id-footnote">Giao lộ {target} nhận xe từ các giao lộ khác. Để tạo cao điểm, hãy điều chỉnh nguồn xe ở giao lộ phía trước.</p>}
    <p className="id-footnote">{selected && supported ? scope : controlMessage}</p>
    {!options.length && <p className="id-footnote">Đang chờ bộ điều khiển cung cấp danh sách kịch bản.</p>}
    {command.pending && <p role="status" className="id-feedback">Đang chờ bộ điều khiển phản hồi…</p>}
    {command.feedback && <p role="status" className={`id-feedback ${command.feedback.phase === 'failed' ? 'is-error' : ''}`}>{command.feedback.message}</p>}
    {confirming && <DetailConfirmDialog title={`Áp dụng kịch bản ${trafficLabel(selected)} tại giao lộ ${target}?`} onCancel={() => setConfirming(false)} onConfirm={() => {
      if (disabled || !supported) return
      setConfirming(false)
      void command.execute(`Kịch bản → ${trafficLabel(selected)}`, () => setScenario(selected, intersectionId), { field: 'scenario', value: selected })
    }}><p>{scope}</p><p>Hệ thống sẽ kiểm tra khả năng kết hợp kịch bản và điều kiện của làn xe. Thay đổi giữa lượt có thể ảnh hưởng đến kết quả so sánh. Hãy chạy thử nghiệm riêng khi so sánh các chiến lược.</p></DetailConfirmDialog>}
  </DetailSection>
}
