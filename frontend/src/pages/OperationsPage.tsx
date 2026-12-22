import {useOperationsLos} from '@/hooks/useOperationsLos'
import {TrafficMap} from '@/components/operations/TrafficMap'
import { useNavigate } from 'react-router-dom'
import { Car, Clock3, Gauge } from 'lucide-react'
import { useIntersectionList } from '@/hooks/useIntersectionList'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { useLiveVehicleStream } from '@/hooks/useLiveVehicleStream'
import { useRlAgentStatus } from '@/hooks/useRlAgentStatus'
import { junctionLabel, operationsError, trafficLabel } from '@/utils/operationsLabels'
import { DataNotice, MetricStrip, PageHeader, Panel, PanelHeader, StatusPill } from '@/components/operations/OperationalUI'

function formatLifecycleLabel(
  run: { status?: string | null; runtimeLiveness?: string | null; terminationReason?: string | null } | null | undefined,
  liveStatus: string,
): string {
  if (!run?.status) return 'Chưa có dữ liệu'
  if (run.status === 'RUNNING') {
    if (run.runtimeLiveness === 'UNCERTAIN') return 'Đang chạy · Chưa xác nhận được kết nối'
    if (liveStatus !== 'connected') return 'Đang chạy · Tạm dừng hoặc chờ dữ liệu mới'
    return 'Đang chạy'
  }
  if (run.status === 'STOPPED') return 'Đã dừng theo yêu cầu'
  if (run.status === 'INCOMPLETE') {
    return run.terminationReason
      ? `Chưa hoàn tất · Dừng đột ngột (${run.terminationReason})`
      : 'Chưa hoàn tất · Dừng đột ngột'
  }
  if (run.status === 'COMPLETE') return 'Đã hoàn thành'
  return trafficLabel(run.status)
}

export function OperationsPage() {
  const navigate = useNavigate()
  const current = useCurrentRun()
  const los = useOperationsLos(current.data?.simulationRunId ?? undefined)
  const inventory = useIntersectionList()
  const live = useLiveVehicleStream(true)
  const rl = useRlAgentStatus(true)
  const stats = live.status === 'connected' ? live.stats : null
  const progress = current.data?.intersections ?? {}
  const ready = Object.values(progress).filter(p => p.projectionStatus === 'APPLIED').length
  // Asynchronous intersection snapshots are ranked individually, never summed.
  const ranked = [...(inventory.intersections ?? [])].sort((a, b) =>
    (b.totalVehicleCount ?? -1) - (a.totalVehicleCount ?? -1))
  return <div className="ops-page ops-overview">
    <PageHeader title="Vận hành giao thông" description="Theo dõi giao thông và trạng thái điều khiển đèn theo thời gian thực." meta={<><StatusPill tone={live.status === 'connected' ? 'healthy' : 'warning'}>TraCI · {trafficLabel(live.status)}</StatusPill><span>Lượt mô phỏng · {current.data?.simulationRunId ?? 'Chưa xác định'}</span></>} />
    <div className="simulation-context"><span>Trạng thái · {formatLifecycleLabel(current.data, live.status)}</span><span>Đồng bộ dữ liệu · {trafficLabel(current.data?.projectionStatus)}</span><span>Đã cập nhật · {current.data ? `${ready}/${Object.keys(progress).length} giao lộ` : 'Chưa xác định'}</span><span>Thời gian mô phỏng · {live.simulationTime ?? '—'} s</span></div>
    <MetricStrip metrics={[
      { label: 'Xe trên mạng lưới', value: stats ? stats.vehicleCount.toLocaleString() : '—', unit: 'xe', icon: <Car size={17} />, meta: 'Số xe ghi nhận trong khung TraCI', unavailable: !stats },
      { label: 'Vận tốc trung bình', value: stats ? stats.averageSpeed.toLocaleString('vi-VN', { maximumFractionDigits: 2 }) : '—', unit: 'km/h', icon: <Gauge size={17} />, meta: 'Tính trên các xe có dữ liệu TraCI', unavailable: !stats },
      { label: 'Xe đang dừng', value: stats ? stats.waitingVehicles.toLocaleString() : '—', unit: 'xe', icon: <Clock3 size={17} />, meta: 'Xe có vận tốc dưới 0,1 m/s', unavailable: !stats },
    ]} />
    <TrafficMap report={los} live={live} runId={current.data?.simulationRunId} generation={current.data?.runGeneration} />
    <Panel><PanelHeader title="Xếp hạng giao lộ theo số xe" description="Thời điểm ghi nhận có thể khác nhau giữa các giao lộ. Chọn giao lộ để xem đèn tín hiệu và số đo theo hướng vào." />
      {current.isError ? <DataNotice state="error" title="Không tải được lượt mô phỏng" description={operationsError(current.error, 'Không kết nối được Projector hoặc máy chủ')} /> : current.isLoading ? <DataNotice state="loading" title="Đang xác định lượt mô phỏng" description="Đang đọc dữ liệu từ Projector V1." /> : !current.data ? <DataNotice state="empty" title="Chưa có lượt mô phỏng đang chạy" description="Khởi động mô phỏng để xem tình hình giao thông." /> : inventory.isError ? <DataNotice state="error" title="Không tải được danh sách giao lộ từ Orion" description={inventory.statusMessage} /> : <>
        {Object.entries(progress).filter(([, p]) => p.projectionStatus !== 'APPLIED').map(([id, p]) => <p key={id}>{junctionLabel(id)} · {trafficLabel(p.projectionStatus)}</p>)}
        <div className="ranking-list">{ranked.map((item, i) => <button className="ranking-row" key={item.id} onClick={() => item.id && navigate(`/intersections/${encodeURIComponent(item.id)}`)}>
          <span className="ranking-index">{i + 1}</span><span className="ranking-main"><strong>{junctionLabel(item.id ?? '', item.name)}</strong><small>{item.totalVehicleCount ?? '—'} xe · Giây mô phỏng {item.simulationTime ?? '—'} · {trafficLabel(item.currentPhase)}</small></span><span>{trafficLabel(item.overallTrafficStatus ?? item.derivedTrafficState ?? item.projectionStatus)}</span>
        </button>)}</div>
        {!ranked.length && <DataNotice state="empty" title="Đang chờ số liệu của lượt hiện tại" description="Danh sách sẽ tự cập nhật khi có dữ liệu." />}
      </>}
    </Panel>
    <Panel><PanelHeader title="Trạng thái bộ điều khiển" description="Theo dõi quyết định và phần thưởng của tác nhân tại từng giao lộ." actions={<button className="text-button" onClick={() => navigate('/adaptive-control')}>Xem điều khiển thích ứng</button>} />
      {rl.isError ? <DataNotice state="warning" title="Chưa có trạng thái bộ điều khiển" description="Dữ liệu giao thông trực tiếp vẫn có thể được cập nhật." /> : !rl.enabled ? <p>Chưa bật điều khiển thích ứng.</p> : <div className="agent-table">{rl.agents.map(a => <div className="agent-row" key={a.id}><strong>Giao lộ {a.id}</strong><span>Quyết định · {trafficLabel(a.action)}</span><span>Pha đèn · {trafficLabel(a.phase)}</span><span>Phần thưởng · {a.reward ?? '—'}</span></div>)}</div>}
    </Panel>
  </div>
}
