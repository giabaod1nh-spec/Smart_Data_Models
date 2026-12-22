import {PreviewSignalTable} from '@/components/intersection/PreviewSignalTable'
import {UI_PREVIEW_MODE} from '@/utils/uiPreviewMode'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Clock3, RefreshCw } from 'lucide-react'
import { useRealtimeIntersection } from '@/hooks/useRealtimeIntersection'
import { useIntersectionControlContext } from '@/hooks/useIntersectionControlContext'
import { useRealtimeEventFeed } from '@/hooks/useRealtimeEventFeed'
import { RealtimeEventFeed } from '@/components/feedback/RealtimeEventFeed'
import { DataNotice, StatusPill } from '@/components/operations/OperationalUI'
import { ApproachMonitoringTable } from '@/components/intersection/ApproachMonitoringTable'
import { IntersectionSignalPanel } from '@/components/intersection/IntersectionSignalPanel'
import { IntersectionConditionsPanel } from '@/components/intersection/IntersectionConditionsPanel'
import { IntersectionScenarioPanel } from '@/components/intersection/IntersectionScenarioPanel'
import { IntersectionTrends } from '@/components/intersection/IntersectionTrends'
import { operationsError, trafficLabel } from '@/utils/operationsLabels'
import { buildApproachRows, detailScope, snapshotCaptureAge } from '@/utils/intersectionDetail'
import { intersectionName } from '@/utils/trafficPresentation'
import { setStoredSelectedIntersectionId } from '@/utils/navigation'
import { classifyApiError } from '@/utils/apiErrors'
import '@/styles/intersection-detail.css'

type RealtimeQuery = ReturnType<typeof useRealtimeIntersection>

export function IntersectionDetailPage() {
  const { intersectionId } = useParams<{ intersectionId: string }>()
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const query = useRealtimeIntersection(intersectionId)
  const run = query.currentRun.data
  const scope = detailScope(run?.simulationRunId, run?.runGeneration, intersectionId ?? '')

  useEffect(() => { if (intersectionId) setStoredSelectedIntersectionId(intersectionId) }, [intersectionId])
  useEffect(() => {
    const metadata = query.data?.metadata
    if (!metadata || !intersectionId) return
    const next = new URLSearchParams(params)
    if (metadata.simulationRunId) next.set('simulationRunId', metadata.simulationRunId)
    if (metadata.scenarioId) next.set('scenarioId', metadata.scenarioId)
    next.set('intersectionId', intersectionId)
    if (next.toString() !== params.toString()) navigate({ pathname: location.pathname, search: next.toString() }, { replace: true })
  }, [query.data?.metadata, intersectionId, params, navigate, location.pathname])

  if (!intersectionId) return <DataNotice state="error" title="Thiếu mã giao lộ" description="Chọn một giao lộ trong danh sách." />
  return <IntersectionDashboard key={scope} scope={scope} intersectionId={intersectionId} query={query}
    onBack={() => navigate(params.get('from')==='operations' ? '/operations' : `/analytics${params.toString() ? `?${params.toString()}` : ''}`)} />
}

function IntersectionDashboard({ intersectionId, query, scope, onBack }: {
  intersectionId: string; query: RealtimeQuery; scope: string; onBack: () => void
}) {
  const { data, isLoading, isError, error, dataUpdatedAt, requestMetricsRefresh } = query
  const [params] = useSearchParams()
  const run = query.currentRun.data
  const intersection = data?.intersection
  const metadata = data?.metadata
  const sensors = data?.vehicleSensors ?? []
  const lights = data?.trafficLights ?? []
  const rows = buildApproachRows(intersection, sensors, lights)
  const running = run?.status === 'RUNNING'
  const controls = useIntersectionControlContext(run?.simulationRunId, run?.runGeneration, running)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer) }, [])
  const age = snapshotCaptureAge(metadata?.freshnessSeconds, metadata?.capturedAt, dataUpdatedAt, now)
  const delayed = Boolean(data) && (isError || (age !== null && age > 5))
  const terminal = ['COMPLETE', 'STOPPED', 'INCOMPLETE'].includes(run?.status ?? '')
  const node = intersectionId.replace('urn:ngsi-ld:Intersection:', '')
  const participant = controls.data?.scenarios.intersections.includes(node) === true
  const controlsReady = Boolean(running && !controls.isError && controls.data && participant)
  const controlMessage = !running ? 'Chỉ có thể điều khiển khi lượt mô phỏng đang chạy.'
    : controls.isLoading ? 'Đang kiểm tra các lệnh được hỗ trợ…'
    : controls.isError ? operationsError(controls.error, 'Mất kết nối bộ điều khiển. Hệ thống vẫn tiếp tục giám sát.')
    : !participant ? 'Bộ điều khiển chưa hỗ trợ giao lộ này.' : 'Bộ điều khiển đã kết nối đúng lượt mô phỏng.'
  const { events, addCommandEvent, clearFeed } = useRealtimeEventFeed(data)
  const completeSensors = rows.length > 0 && rows.every(row => row.sensor !== null)
  const status = terminal ? trafficLabel(run!.status) : !data ? isLoading ? 'Đang tải' : run ? 'Đang chờ dữ liệu' : 'Đang chờ' : delayed ? 'Đang chờ cập nhật' : 'Dữ liệu hiện tại'

  function onAccepted() {
    requestMetricsRefresh()
    void controls.refetch()
    addCommandEvent('Đã tiếp nhận lệnh điều khiển', 'Đang chờ bộ điều khiển thực thi và cập nhật số liệu.', 'blue')
  }

  return <div className="intersection-detail">
    <header className="id-header">
      <div className="id-breadcrumb"><button className="id-back" onClick={onBack} id="detail-back-btn"><ArrowLeft size={14} /> {params.get('from')==='operations'?'Về bản đồ':'Về phân tích giao thông'}</button><span>Giám sát giao lộ</span></div>
      <div className="id-title-row"><div><p className="id-eyebrow">Giao lộ {node}</p><h1>{intersectionName(intersectionId, intersection?.name)}</h1>
        <p className="id-description">Chọn hướng vào để xem tình trạng giao thông và đèn tín hiệu trên từng đoạn đường.</p></div>
        <div className="id-header-actions"><StatusPill tone={terminal ? 'neutral' : data ? 'info' : 'neutral'}>{status}</StatusPill>
          <button className="id-button" onClick={() => void query.refetch()} disabled={query.isFetching} aria-label="Làm mới dữ liệu giao lộ"><RefreshCw size={13} className={query.isFetching ? 'animate-spin' : ''} /> Làm mới</button></div>
      </div>
      <div className="id-context-bar"><span><Clock3 size={13} /> Thời gian mô phỏng <strong>{metadata?.simulationTime == null ? '—' : metadata.simulationTime.toLocaleString('vi-VN') + ' s'}</strong></span>
        <span>Kịch bản ghi nhận <strong>{metadata?.scenarioId ? trafficLabel(metadata.scenarioId) : 'Chưa có dữ liệu'}</strong></span>
        <span>Thời gian từ lần ghi nhận <strong>{age === null ? 'Chưa có dữ liệu' : `${age.toFixed(1)} s`}</strong></span>
        <span>Trạng thái lượt chạy <strong>{run?.status ? trafficLabel(run.status) : 'Chưa chọn lượt'}</strong></span>
        {data && <span className="id-update-note">{delayed && !terminal ? 'Đang hiển thị lần ghi nhận cuối trong khi chờ cập nhật' : 'Dữ liệu cùng thời điểm tại giao lộ'}</span>}
      </div>
      <details className="id-run-details"><summary>Lượt mô phỏng và nguồn dữ liệu</summary><dl><div><dt>Lượt đang chọn</dt><dd>{run?.simulationRunId ?? 'Chưa chọn'}</dd></div><div><dt>Phiên chạy</dt><dd>{run?.runGeneration ?? 'Chưa có dữ liệu'}</dd></div>
        <div><dt>Mã lần ghi nhận</dt><dd>{metadata?.observationId ?? 'Đang chờ dữ liệu'}</dd></div><div><dt>Thời điểm ghi nhận</dt><dd>{metadata?.capturedAt ?? 'Chưa có dữ liệu'}</dd></div><div><dt>Nguồn dữ liệu</dt><dd>SUMO → Bản ghi V1 → Projector → Orion → Spring</dd></div></dl></details>
    </header>

    {!data && !isLoading && <DataNotice state={isError && classifyApiError(error) !== 'unavailable' ? 'error' : 'empty'}
      title={!run ? 'Chưa chọn lượt mô phỏng đang chạy' : 'Đang chờ lần ghi nhận đồng bộ đầu tiên'}
      description={isError ? operationsError(error, 'Số đo sẽ hiển thị khi có bản ghi tiếp theo.') : 'Chưa có dữ liệu hiển thị. Hệ thống sẽ tự cập nhật.'} />}
    {data && !completeSensors && <p className="id-partial-note" role="status">Một số cảm biến chưa gửi dữ liệu. Dấu — biểu thị số đo còn thiếu.</p>}

    {UI_PREVIEW_MODE&&!run&&!data
      ? <PreviewSignalTable node={node}/>
      : <ApproachMonitoringTable node={node} run={metadata?.simulationRunId??run?.simulationRunId??undefined} rows={rows} lights={lights} loading={isLoading}
          stale={delayed||terminal||!running||run?.runtimeLiveness==='UNCERTAIN'} time={metadata?.simulationTime} />}
    <div className="id-monitoring-grid">
      <IntersectionSignalPanel node={node} rows={rows} lights={lights} time={metadata?.simulationTime}
        preview={UI_PREVIEW_MODE&&!run&&!data} stale={delayed||terminal||!running||run?.runtimeLiveness==='UNCERTAIN'}/>
      <IntersectionConditionsPanel intersection={intersection} /></div>
    <IntersectionTrends data={data} scope={scope} rows={rows} />
    <IntersectionScenarioPanel intersectionId={intersectionId} currentScenario={metadata?.scenarioId ?? null}
      catalog={controls.isError ? undefined : controls.data?.scenarios}
      controlsReady={controlsReady} controlMessage={controlMessage} onAccepted={onAccepted} snapshotUpdatedAt={dataUpdatedAt} />
    <details className="id-panel id-session-events"><summary>Nhật ký sự kiện <span className="id-caption">{events.length} sự kiện trong lượt này</span></summary>
      <div className="id-event-content"><RealtimeEventFeed events={events} onClear={clearFeed} /></div></details>
    <footer className="id-page-note">Số liệu giám sát trực tiếp có thể khác kết quả đánh giá TCCS và dữ liệu lịch sử đã công bố.</footer>
  </div>
}
