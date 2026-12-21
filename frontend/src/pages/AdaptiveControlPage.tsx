import { useState } from 'react'
import { BrainCircuit, CircleGauge, Rows3 } from 'lucide-react'
import { useRlAgentStatus } from '@/hooks/useRlAgentStatus'
import { useSetControlMode } from '@/hooks/useControlCommand'
import { DataNotice, MetricStrip, PageHeader, Panel, PanelHeader, StatusPill } from '@/components/operations/OperationalUI'
import { classifyApiError } from '@/utils/apiErrors'

const signals: Record<string, string> = {
  KEEP_CURRENT_PHASE: 'Giữ pha', SWITCH_TO_NEXT_PHASE: 'Chuyển pha',
  KEEP: 'Giữ pha', SWITCH: 'Chuyển pha', UNKNOWN: 'Chưa xác định',
  NS_GREEN: 'Xanh Bắc – Nam', NS_YELLOW: 'Vàng Bắc – Nam',
  EW_GREEN: 'Xanh Đông – Tây', EW_YELLOW: 'Vàng Đông – Tây', ALL_RED: 'Đỏ tất cả các hướng',
}

function signalLabel(code?: string | null) {
  return code ? signals[code] ?? code : '—'
}

function formatNumber(value: number, digits: number) {
  return Number(value).toLocaleString('vi-VN', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function AdaptiveControlPage() {
  const rl = useRlAgentStatus(true)
  const modeMutation = useSetControlMode()
  const [feedback, setFeedback] = useState<string | null>(null)

  const activateAdaptive = async () => {
    setFeedback(null)
    try {
      const response = await modeMutation.mutateAsync({ mode: 'ADAPTIVE' })
      setFeedback(response.queued ? 'Đã đưa lệnh vào hàng đợi. Chờ bộ điều khiển xác nhận chuyển sang chế độ thích ứng.' : 'Bộ điều khiển đã tiếp nhận lệnh bật chế độ thích ứng.')
    } catch (error) {
      const kind = classifyApiError(error)
      setFeedback(kind === 'unauthorized' ? 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'
        : kind === 'forbidden' ? 'Tài khoản của bạn không có quyền thay đổi chế độ điều khiển.'
          : 'Không thể bật chế độ thích ứng. Kiểm tra kết nối với API điều khiển và trạng thái SUMO.')
    }
  }

  const global = rl.globalMetrics
  const spillbackAgents = rl.agents.filter((agent) => agent.spillback_detected).length

  return <div className="ops-page">
    <PageHeader
      title="Điều khiển thích ứng"
      description="Theo dõi quyết định điều khiển đèn của các tác nhân DQN và tình trạng hàng chờ tại từng giao lộ."
      meta={<StatusPill tone={rl.enabled ? 'healthy' : rl.isError ? 'critical' : 'neutral'} pulse={rl.enabled}>{rl.enabled ? 'Đang hoạt động' : rl.isError ? 'Không kết nối được bộ điều khiển' : 'Chưa kích hoạt'}</StatusPill>}
      actions={<button className="primary-action" disabled={rl.enabled || modeMutation.isPending} onClick={() => void activateAdaptive()}>{modeMutation.isPending ? 'Đang gửi lệnh…' : rl.enabled ? 'Đã bật chế độ thích ứng' : 'Bật chế độ thích ứng'}</button>}
    />
    {feedback && <div className="inline-feedback" role="status">{feedback}</div>}
    <MetricStrip metrics={[
      { label: 'Tác nhân đang hoạt động', value: String(rl.agents.length), icon: <BrainCircuit size={17} />, meta: 'Theo trạng thái bộ điều khiển' },
      { label: 'Phần thưởng toàn mạng', value: global?.globalReward !== undefined ? formatNumber(global.globalReward, 3) : '—', icon: <CircleGauge size={17} />, meta: 'Theo bộ điều khiển', unavailable: global?.globalReward === undefined },
      { label: 'Số xe trung bình trong hàng chờ', value: global?.averageQueue !== undefined ? formatNumber(global.averageQueue, 1) : '—', unit: 'xe', icon: <Rows3 size={17} />, meta: 'Theo bộ điều khiển', unavailable: global?.averageQueue === undefined },
      { label: 'Số xe đang chờ trung bình', value: global?.averageWaitingVehicles !== undefined ? formatNumber(global.averageWaitingVehicles, 1) : '—', unit: 'xe', icon: <Rows3 size={17} />, meta: 'Theo bộ điều khiển', unavailable: global?.averageWaitingVehicles === undefined },
      { label: 'Cảnh báo tràn hàng chờ', value: String(spillbackAgents), tone: spillbackAgents ? 'warning' : 'healthy', meta: 'Số tác nhân đang báo tràn hàng chờ' },
    ]} />

    <div className="adaptive-layout">
      <Panel className="adaptive-agents-panel">
        <PanelHeader title="Trạng thái từng tác nhân" description="Quyết định điều khiển, pha đèn và tình trạng giao thông tại từng giao lộ" />
        {rl.isLoading ? <DataNotice state="loading" title="Đang tải trạng thái điều khiển" description="Đang lấy dữ liệu từ bộ điều khiển." /> : rl.isError ? <DataNotice state="error" title="Không tải được trạng thái điều khiển thích ứng" description="Không kết nối được với bộ điều khiển. Dữ liệu giao thông trực tiếp vẫn có thể được cập nhật." /> : !rl.enabled || rl.agents.length === 0 ? <DataNotice state="empty" title="Chưa có quyết định điều khiển" description="Quyết định của từng tác nhân sẽ hiển thị khi chế độ thích ứng hoạt động và có dữ liệu." /> : (
          <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>Tác nhân</th><th>Quyết định</th><th>Pha đèn</th><th>Hàng chờ (xe)</th><th>Đang chờ (xe)</th><th>Phần thưởng</th><th>Giao lộ lân cận</th><th>Tràn hàng chờ</th></tr></thead><tbody>{rl.agents.map((agent) => <tr key={agent.id}><td><strong>{agent.id}</strong></td><td><span className="action-code">{signalLabel(agent.action)}</span></td><td>{signalLabel(agent.phase)}</td><td className="numeric">{agent.queue?.toLocaleString('vi-VN') ?? '—'}</td><td className="numeric">{agent.waiting?.toLocaleString('vi-VN') ?? '—'}</td><td className={`numeric ${(agent.reward ?? 0) < 0 ? 'value-critical' : 'value-positive'}`}>{agent.reward !== undefined ? formatNumber(agent.reward, 3) : '—'}</td><td>{agent.neighbors?.join(', ') || '—'}</td><td>{agent.spillback_detected ? <StatusPill tone="warning">Có</StatusPill> : <StatusPill tone="healthy">Không</StatusPill>}</td></tr>)}</tbody></table></div>
        )}
      </Panel>

      <Panel>
        <PanelHeader title="Cách đọc quyết định điều khiển" description="Dữ liệu hiện có và giới hạn khi diễn giải" />
        <div className="evidence-list">
          <div><span>Quyết định của tác nhân</span><strong>Giữ pha / Chuyển pha</strong><small>Tác nhân đề xuất duy trì pha đèn hiện tại hoặc chuyển sang pha tiếp theo.</small></div>
          <div><span>Thông tin đi kèm</span><strong>Hàng chờ, số xe đang chờ, pha đèn và tình trạng tràn hàng chờ</strong><small>Các chỉ số này mô tả tình trạng giao thông tại thời điểm ra quyết định.</small></div>
          <div><span>Lý do ra quyết định</span><strong>Chưa có dữ liệu</strong><small>Bộ điều khiển chưa cung cấp lý do chọn từng hành động.</small></div>
        </div>
      </Panel>

      <Panel>
        <PanelHeader title="Lịch sử quyết định" description="Các quyết định theo thời gian mô phỏng" />
        <DataNotice state="empty" title="Chưa có lịch sử quyết định" description="Hệ thống hiện chỉ cung cấp trạng thái mới nhất của từng tác nhân." />
      </Panel>
    </div>
  </div>
}
