import { useMemo, useState } from 'react'
import { BrainCircuit, CircleGauge, Gauge, Rows3, ShieldAlert } from 'lucide-react'
import { useRlAgentStatus } from '@/hooks/useRlAgentStatus'
import { useSetControlMode } from '@/hooks/useControlCommand'
import { DataNotice, MetricStrip, PageHeader, Panel, PanelHeader, StatusPill } from '@/components/operations/OperationalUI'
import { apiErrorMessage } from '@/utils/apiErrors'
import type { LiveAgentStatus } from '@/types/liveTraffic'

const DIRECTIONS: Array<{ key: string; label: string }> = [
  { key: 'North', label: 'Bắc (N)' },
  { key: 'South', label: 'Nam (S)' },
  { key: 'East', label: 'Đông (E)' },
  { key: 'West', label: 'Tây (W)' },
]

function isSwitchAction(action?: string | null, actionId?: number): boolean {
  if (actionId === 1) return true
  return typeof action === 'string' && action.toUpperCase().includes('SWITCH')
}

function actionLabel(agent: LiveAgentStatus, enabled: boolean): string {
  if (!enabled || !agent.action) return 'Chờ'
  return isSwitchAction(agent.action, agent.action_id) ? 'Chuyển pha' : 'Giữ pha'
}

export function AdaptiveControlPage() {
  const rl = useRlAgentStatus(true)
  const modeMutation = useSetControlMode()
  const [feedback, setFeedback] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [historyNode, setHistoryNode] = useState<string>('ALL')
  const [switchOnly, setSwitchOnly] = useState<boolean>(false)

  const toggleControlMode = async (targetMode: 'ADAPTIVE' | 'FIXED') => {
    setFeedback(null)
    try {
      const response = await modeMutation.mutateAsync({ mode: targetMode })
      const modeName = targetMode === 'ADAPTIVE' ? 'điều khiển thích ứng' : 'đèn cố định'
      setFeedback(
        response.queued
          ? `Đã gửi lệnh chuyển sang ${modeName}. Đang chờ runtime xác nhận.`
          : `Đã áp dụng chế độ ${modeName}.`,
      )
    } catch (error) {
      setFeedback(apiErrorMessage(error, 'Không thể chuyển chế độ điều khiển. Kiểm tra Control API và SUMO runtime.'))
    }
  }

  const global = rl.globalMetrics
  const spillbackAgents = rl.agents.filter((agent) => agent.spillback_detected).length
  const activeAgentCount = rl.enabled ? rl.agents.length : 0

  const selectedAgent = useMemo(() => {
    if (rl.agents.length === 0) return null
    return rl.agents.find((a) => a.id === selectedId) ?? rl.agents[0]
  }, [rl.agents, selectedId])

  const filteredHistory = useMemo(() => {
    return rl.history.filter((item) => {
      if (historyNode !== 'ALL' && item.id !== historyNode) return false
      if (switchOnly && !isSwitchAction(item.action, item.action_id)) return false
      return true
    })
  }, [rl.history, historyNode, switchOnly])

  const queuePcu = global?.averageStoppedPcu ?? global?.averageQueue
  const nodeFilterOptions = useMemo(() => {
    const ids = rl.agents.map((a) => a.id)
    return ids.length > 0 ? ['ALL', ...ids] : ['ALL', 'A', 'B', 'C', 'D', 'M']
  }, [rl.agents])

  return (
    <div className="ops-page">
      <PageHeader
        title="Điều khiển thích ứng"
        description="Trạng thái tác nhân DQN, giải thích quyết định và lịch sử chuyển pha tại các giao lộ."
        meta={
          <StatusPill tone={rl.enabled ? 'healthy' : rl.isError ? 'critical' : 'neutral'} pulse={rl.enabled}>
            {rl.enabled ? `Đang hoạt động · ${rl.mode ?? 'ADAPTIVE'}` : rl.isError ? 'Mất kết nối bộ điều khiển' : `Đèn cố định · ${rl.mode ?? 'FIXED'}`}
          </StatusPill>
        }
        actions={
          <button
            className="primary-action"
            disabled={modeMutation.isPending}
            onClick={() => void toggleControlMode(rl.enabled ? 'FIXED' : 'ADAPTIVE')}
          >
            {modeMutation.isPending
              ? 'Đang gửi lệnh…'
              : rl.enabled
                ? 'Chuyển về đèn cố định'
                : 'Bật điều khiển thích ứng'}
          </button>
        }
      />

      {feedback && (
        <div className="inline-feedback" role="status">
          {feedback}
        </div>
      )}

      <MetricStrip
        metrics={[
          {
            label: 'Tác nhân đang hoạt động',
            value: String(activeAgentCount),
            icon: <BrainCircuit size={17} />,
            meta: rl.enabled ? 'A, B, C, D, M đang điều khiển' : 'Đang ở trạng thái chờ',
          },
          {
            label: 'Phần thưởng toàn mạng',
            value: rl.enabled && global?.globalReward !== undefined ? Number(global.globalReward).toFixed(3) : '—',
            icon: <CircleGauge size={17} />,
            meta: 'Theo bộ điều khiển',
            unavailable: !rl.enabled || global?.globalReward === undefined,
          },
          {
            label: 'Hàng chờ TB (PCU)',
            value: queuePcu !== undefined ? Number(queuePcu).toFixed(1) : '—',
            unit: 'PCU',
            icon: <Rows3 size={17} />,
            meta:
              global?.averageWaitingVehicles !== undefined
                ? `Xe dừng TB: ${Number(global.averageWaitingVehicles).toFixed(1)} xe`
                : 'Theo bộ điều khiển',
            unavailable: queuePcu === undefined,
          },
          {
            label: 'Tốc độ TB toàn mạng',
            value: global?.averageSpeedKmh !== undefined ? Number(global.averageSpeedKmh).toFixed(1) : '—',
            unit: 'km/h',
            icon: <Gauge size={17} />,
            meta:
              global?.averageDensityPcuPerKm !== undefined
                ? `Mật độ TB: ${Math.round(Number(global.averageDensityPcuPerKm))} PCU/km`
                : 'Theo cảm biến tiếp cận',
            unavailable: global?.averageSpeedKmh === undefined,
          },
          {
            label: 'Cảnh báo tràn hàng chờ',
            value: String(spillbackAgents),
            tone: spillbackAgents ? 'warning' : 'healthy',
            icon: <ShieldAlert size={17} />,
            meta: 'Số tác nhân đang báo tràn hàng chờ',
          },
        ]}
      />

      <div className="adaptive-layout">
        <Panel className="adaptive-agents-panel">
          <PanelHeader
            title="Trạng thái từng tác nhân"
            description="Nhấn vào một giao lộ để xem giải thích quyết định và đặc trưng 4 hướng"
          />

          {!rl.enabled && rl.agents.length > 0 && (
            <div className="adaptive-standby-banner">
              <div>
                <strong>Đang chạy chế độ đèn cố định (FIXED)</strong>
                Các tác nhân đang ở trạng thái sẵn sàng; bảng bên dưới hiển thị pha đèn cố định hiện tại.
              </div>
              <button
                className="primary-action"
                disabled={modeMutation.isPending}
                onClick={() => void toggleControlMode('ADAPTIVE')}
              >
                Bật điều khiển thích ứng
              </button>
            </div>
          )}

          {rl.isLoading ? (
            <DataNotice state="loading" title="Đang tải trạng thái tác nhân" description="Đang đọc dữ liệu từ Control API /rl/status." />
          ) : rl.isError ? (
            <DataNotice state="error" title="Không thể kết nối bộ điều khiển" description="Endpoint /rl/status chưa phản hồi. Hãy kiểm tra SUMO và Control API." />
          ) : rl.agents.length === 0 ? (
            <DataNotice state="empty" title="Chưa có quyết định điều khiển" description="Khởi chạy mô phỏng SUMO hoặc bật chế độ thích ứng để xem trạng thái từng giao lộ." />
          ) : (
            <div className="ops-table-wrap">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Giao lộ</th>
                    <th>Pha &amp; Tuổi pha</th>
                    <th>Quyết định</th>
                    <th>Q(Giữ) / Q(Chuyển)</th>
                    <th className="numeric">Hàng chờ</th>
                    <th className="numeric">Tốc độ</th>
                    <th className="numeric">Tràn làn</th>
                  </tr>
                </thead>
                <tbody>
                  {rl.agents.map((agent) => {
                    const selected = selectedAgent?.id === agent.id
                    const elapsed = agent.phase_elapsed ?? 0
                    const maxGreen = agent.max_green_sec ?? 60
                    const minGreen = agent.min_green_sec ?? 10
                    const progressPct = Math.min(100, Math.max(0, (elapsed / Math.max(maxGreen, 1)) * 100))
                    const minMarkPct = Math.min(100, (minGreen / Math.max(maxGreen, 1)) * 100)
                    const switched = isSwitchAction(agent.action, agent.action_id)
                    const qKeep = agent.q_keep ?? 0
                    const qSwitch = agent.q_switch ?? 0
                    const keepShare = Math.max(15, Math.min(85, 50 + (qKeep - qSwitch) * 80))

                    return (
                      <tr
                        key={agent.id}
                        className={`adaptive-row${selected ? ' is-selected' : ''}${!rl.enabled ? ' is-standby' : ''}`}
                        onClick={() => setSelectedId(agent.id)}
                      >
                        <td>
                          <strong>{agent.node_label ?? agent.id}</strong>
                          <small>{agent.directions ? `${Object.keys(agent.directions).length} nhánh` : agent.display_id ?? ''}</small>
                        </td>
                        <td className="adaptive-phase-cell">
                          <div className="adaptive-phase-head">
                            <span>
                              <span className={`adaptive-phase-dot${agent.phase?.startsWith('NS') ? ' ns' : ''}`} />
                              {agent.phase ?? '—'}
                            </span>
                            <span>
                              {elapsed.toFixed(0)}s/{maxGreen.toFixed(0)}s
                            </span>
                          </div>
                          <div className="adaptive-progress">
                            <div
                              className={`adaptive-progress-fill${elapsed >= maxGreen - 5 ? ' warn' : ''}`}
                              style={{ width: `${progressPct}%` }}
                            />
                            <div className="adaptive-progress-mark" style={{ left: `${minMarkPct}%` }} />
                          </div>
                        </td>
                        <td>
                          {!rl.enabled ? (
                            <span className="status-badge muted">{actionLabel(agent, false)}</span>
                          ) : (
                            <span className={`status-badge ${switched ? 'yellow' : 'green'}`}>
                              {actionLabel(agent, true)}
                            </span>
                          )}
                        </td>
                        <td className="adaptive-q-cell">
                          {rl.enabled && agent.q_keep !== undefined && agent.q_switch !== undefined ? (
                            <div>
                              <div className="adaptive-q-nums">
                                <span>K:{qKeep.toFixed(2)}</span>
                                <span>S:{qSwitch.toFixed(2)}</span>
                              </div>
                              <div className="adaptive-q-bar">
                                <div className="adaptive-q-keep" style={{ width: `${keepShare}%` }} />
                                <div className="adaptive-q-switch" />
                              </div>
                            </div>
                          ) : (
                            <span>—</span>
                          )}
                        </td>
                        <td className="numeric">
                          <strong>{(agent.stopped_pcu ?? agent.queue ?? 0).toFixed(1)} PCU</strong>
                          <small>{agent.waiting ?? 0} xe dừng</small>
                        </td>
                        <td className="numeric">
                          <strong>{agent.average_speed_kmh !== undefined ? `${agent.average_speed_kmh.toFixed(1)} km/h` : '—'}</strong>
                          <small>{agent.density_pcu_per_km !== undefined ? `${Math.round(agent.density_pcu_per_km)} /km` : ''}</small>
                        </td>
                        <td className="numeric">
                          {agent.spillback_detected ? (
                            <StatusPill tone="warning">Cảnh báo</StatusPill>
                          ) : (
                            <StatusPill tone="healthy">Ổn định</StatusPill>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel>
          <PanelHeader
            title="Giải thích quyết định"
            description={
              selectedAgent
                ? `${selectedAgent.node_label ?? selectedAgent.id} · ${selectedAgent.phase ?? '—'} (${(selectedAgent.phase_elapsed ?? 0).toFixed(0)}s)`
                : 'Chọn một giao lộ từ bảng bên trái'
            }
          />
          {!selectedAgent ? (
            <DataNotice state="empty" title="Chưa có giao lộ được chọn" description="Dữ liệu giải thích sẽ hiển thị khi có trạng thái từ bộ điều khiển." />
          ) : (
            <>
              <div className="adaptive-reason-box">
                <div className="adaptive-reason-label">Lý do chọn hành động</div>
                <div className="adaptive-reason-text">
                  {selectedAgent.decision_reason ?? 'Chưa có thông tin lý do cho bước quyết định này.'}
                </div>
                {rl.enabled && selectedAgent.q_keep !== undefined && selectedAgent.q_switch !== undefined && (
                  <div className="adaptive-q-summary">
                    <span>Q(Giữ) = {selectedAgent.q_keep.toFixed(2)}</span>
                    <span>Q(Chuyển) = {selectedAgent.q_switch.toFixed(2)}</span>
                    <span>
                      ΔQ = {((selectedAgent.q_delta ?? selectedAgent.q_switch - selectedAgent.q_keep) >= 0 ? '+' : '')}
                      {(selectedAgent.q_delta ?? selectedAgent.q_switch - selectedAgent.q_keep).toFixed(2)}
                    </span>
                  </div>
                )}
              </div>

              <div className="adaptive-dirs-grid">
                {DIRECTIONS.map(({ key, label }) => {
                  const dir = selectedAgent.directions?.[key]
                  if (!dir) {
                    return (
                      <div key={key} className="adaptive-dir-card empty">
                        <div className="adaptive-dir-head">
                          <span>{label}</span>
                        </div>
                        <div className="adaptive-dir-meta">
                          <span>Không có nhánh</span>
                        </div>
                      </div>
                    )
                  }
                  return (
                    <div key={key} className="adaptive-dir-card">
                      <div className="adaptive-dir-head">
                        <span>{label}</span>
                        <span>{(dir.stopped_pcu ?? 0).toFixed(1)} PCU</span>
                      </div>
                      <div className="adaptive-dir-meta">
                        <span>{Math.round(dir.density_pcu_per_km ?? 0)} /km</span>
                        <span>{(dir.speed_kmh ?? 0).toFixed(1)} km/h</span>
                      </div>
                    </div>
                  )
                })}
              </div>
            </>
          )}
        </Panel>

        <Panel>
          <PanelHeader title="Lịch sử quyết định" description="50 bước quyết định gần nhất theo thời gian mô phỏng" />
          <div className="adaptive-history-controls">
            <div className="adaptive-filter-pills">
              {nodeFilterOptions.map((node) => (
                <button
                  key={node}
                  type="button"
                  className={`adaptive-filter-pill${historyNode === node ? ' active' : ''}`}
                  onClick={() => setHistoryNode(node)}
                >
                  {node === 'ALL' ? 'Tất cả' : node}
                </button>
              ))}
            </div>
            <label className="adaptive-switch-toggle">
              <input type="checkbox" checked={switchOnly} onChange={(e) => setSwitchOnly(e.target.checked)} />
              Chỉ Chuyển pha
            </label>
          </div>

          {filteredHistory.length === 0 ? (
            <DataNotice
              state="empty"
              title="Chưa có lịch sử quyết định"
              description="Các quyết định của tác nhân sẽ tự động ghi nhận mỗi 5 giây khi chế độ thích ứng hoạt động."
            />
          ) : (
            <div className="adaptive-history-list">
              {filteredHistory.map((item, idx) => {
                const switched = isSwitchAction(item.action, item.action_id)
                return (
                  <div key={`${item.simulation_time_sec}-${item.id}-${idx}`} className="adaptive-history-item">
                    <div>
                      <div>
                        <code>t={item.simulation_time_sec.toFixed(0)}s</code>{' '}
                        <strong>{item.id}</strong>{' '}
                        <span className={`status-badge ${switched ? 'yellow' : 'green'}`}>
                          {switched ? 'Chuyển' : 'Giữ'}
                        </span>
                      </div>
                      <div className="adaptive-history-meta">
                        {item.phase ?? '—'} · {item.reason}
                      </div>
                    </div>
                    {item.stopped_pcu !== undefined && (
                      <code>{item.stopped_pcu.toFixed(1)} PCU</code>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </Panel>
      </div>
    </div>
  )
}
