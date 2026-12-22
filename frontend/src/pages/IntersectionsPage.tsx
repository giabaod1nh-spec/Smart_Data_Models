import { useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useIntersectionList } from '@/hooks/useIntersectionList'
import { junctionLabel, trafficLabel } from '@/utils/operationsLabels'
import { DataNotice, MetricStrip, PageHeader, Panel, PanelHeader, StatusPill, type StatusTone } from '@/components/operations/OperationalUI'

function tone(status: string | null | undefined): StatusTone {
  const value = (status ?? '').toUpperCase()
  if (value.includes('CRITICAL') || value.includes('SEVERE')) return 'critical'
  if (value.includes('HIGH') || value.includes('CONGEST')) return 'warning'
  if (value.includes('NORMAL') || value.includes('LOW') || value.includes('SMOOTH')) return 'healthy'
  return 'neutral'
}

export function IntersectionsPage() {
  const navigate = useNavigate()
  const { intersections, isLoading, isError, statusMessage, refetch } = useIntersectionList()
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('ALL')
  const filtered = useMemo(() => (intersections ?? []).filter((item) => {
    const label = `${item.id ?? ''} ${item.name ?? ''} ${junctionLabel(item.id, item.name)}`.toLowerCase()
    const status = (item.overallTrafficStatus ?? item.derivedTrafficState ?? 'UNKNOWN').toUpperCase()
    return label.includes(search.toLowerCase()) && (filter === 'ALL' || status.includes(filter))
  }), [intersections, search, filter])
  const critical = (intersections ?? []).filter((item) => tone(item.overallTrafficStatus ?? item.derivedTrafficState) === 'critical').length
  const congested = (intersections ?? []).filter((item) => tone(item.overallTrafficStatus ?? item.derivedTrafficState) === 'warning').length
  const vehicles = (intersections ?? []).reduce((sum, item) => sum + (item.totalVehicleCount ?? 0), 0)

  return <div className="ops-page">
    <PageHeader title="Giao lộ" description="Chọn giao lộ để xem bản đồ, cảm biến, đèn tín hiệu và điều chỉnh kịch bản giao thông." />
    <MetricStrip metrics={[
      { label: 'Giao lộ đang theo dõi', value: String(intersections?.length ?? 0), meta: 'Trong lượt mô phỏng hiện tại' },
      { label: 'Số xe ghi nhận', value: vehicles.toLocaleString(), unit: 'xe', meta: 'Tổng số xe tại các giao lộ' },
      { label: 'Ùn tắc', value: String(congested), tone: congested ? 'warning' : 'healthy', meta: 'Theo trạng thái ghi nhận' },
      { label: 'Nghiêm trọng', value: String(critical), tone: critical ? 'critical' : 'healthy', meta: 'Theo trạng thái ghi nhận' },
    ]} />
    <Panel>
      <PanelHeader title="Danh sách giao lộ" description="Chọn Xem chi tiết để theo dõi hàng chờ và vận tốc theo từng hướng vào." actions={<button className="text-button" onClick={() => void refetch()}>Làm mới</button>} />
      <div className="table-toolbar">
        <label className="search-field"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Tìm theo mã giao lộ hoặc tên đường" aria-label="Tìm giao lộ" /></label>
        <select value={filter} onChange={(event) => setFilter(event.target.value)} aria-label="Lọc theo tình trạng giao thông"><option value="ALL">Tất cả trạng thái</option><option value="CRITICAL">Nghiêm trọng</option><option value="HIGH">Mật độ cao / ùn tắc</option><option value="NORMAL">Bình thường</option></select>
      </div>
      {isLoading ? <DataNotice state="loading" title="Đang tải danh sách giao lộ" description="Đang lấy dữ liệu trực tiếp từ Spring." /> : isError ? <DataNotice state="error" title="Không tải được danh sách giao lộ" description={statusMessage} action={<button className="secondary-action" onClick={() => void refetch()}>Thử lại</button>} /> : filtered.length === 0 ? <DataNotice state="empty" title="Không tìm thấy giao lộ phù hợp" description={intersections?.length ? 'Thử đổi từ khóa hoặc bộ lọc trạng thái.' : 'Chưa có dữ liệu giao lộ cho lượt hiện tại.'} /> : (
        <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>Giao lộ</th><th>Tình trạng giao thông</th><th>Số xe</th><th>Pha đèn hiện tại</th><th>Kịch bản</th><th>Giờ ghi nhận</th><th /></tr></thead><tbody>{filtered.map((item) => {
          const id = item.id ?? ''
          const status = item.overallTrafficStatus ?? item.derivedTrafficState ?? 'Unknown'
          return <tr key={id}><td><strong>{junctionLabel(id, item.name)}</strong><small title={id}>{id}</small></td><td><StatusPill tone={tone(status)}>{trafficLabel(status)}</StatusPill></td><td className="numeric">{item.totalVehicleCount ?? '—'}</td><td><code>{trafficLabel(item.currentPhase)}</code></td><td>{trafficLabel(item.scenarioId)}</td><td>{item.dateObserved ? new Date(item.dateObserved).toLocaleTimeString('vi-VN') : '—'}</td><td><button className="text-button" onClick={() => navigate(`/intersections/${encodeURIComponent(id)}`)}>Xem chi tiết</button></td></tr>
        })}</tbody></table></div>
      )}
    </Panel>
  </div>
}
