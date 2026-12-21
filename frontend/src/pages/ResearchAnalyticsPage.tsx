import { useEffect } from 'react'
import { LaneHeatmap, useLaneRun } from '@/components/analytics/vi/LaneLos'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { CONDITIONS, PURPOSES, viText, viScope, reason } from '@/components/analytics/vi/presentation'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { useResearchDataset, useResearchRuns } from '@/api/researchApi'
import { at, object, samePublication, text, type Purpose, type ResearchRun } from '@/types/research'
import { DataNotice, PageHeader, Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { MetricSummary, PublicationNotice, PurposeBanner, ResearchTable, RunEvidence, RunOptions } from '@/components/analytics/vi/ResearchUI'
import { DirectionChart, ResearchTrend, SignalService, VehicleComposition } from '@/components/analytics/vi/ResearchCharts'
import { TrafficOverview } from '@/components/analytics/vi/TrafficOverview'
import { technicalRow } from '@/components/analytics/vi/trafficRange'
import '@/styles/research.css'

const windowId = (r: { startTime: number; endTime: number }) => `${r.startTime}:${r.endTime}`
export function ResearchAnalyticsPage() {
  const catalog = useResearchRuns()
  const current = useCurrentRun()
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  function set(values: Record<string, string>) { setParams(prev => { const next = new URLSearchParams(prev); Object.entries(values).forEach(([k, v]) => v ? next.set(k, v) : next.delete(k)); return next }) }
  const condition = params.get('condition') ?? ''
  const strategy = params.get('strategy') ?? ''
  const runs = (catalog.data ?? []).filter(r => r.publication.runId === params.get('run') || (!condition || at(r.metadata, 'manifest', 'measurement', 'traffic_condition') === condition) && (!strategy || at(r.metadata, 'manifest', 'control_mode') === strategy))
  const runId = params.get('run') ?? params.get('losRun') ?? ''
  const defaultRunId = (runs.find(r => r.publication.runId === current.data?.simulationRunId) ?? runs.find(r => r.publication.status === 'PUBLISHED') ?? runs[0])?.publication.runId
  useEffect(() => {
    if (!params.get('run') && (params.get('losRun') || defaultRunId)) setParams(prev => {
      if (prev.get('run')) return prev
      const next = new URLSearchParams(prev); next.set('run', prev.get('losRun') || defaultRunId!); next.delete('losRun'); next.delete('los23'); return next
    }, { replace: true })
  }, [defaultRunId, params, setParams])
  const selected = runs.find(r => r.publication.runId === runId)
  const purpose: Purpose = PURPOSES.includes(params.get('purpose') as Purpose) ? params.get('purpose') as Purpose : 'OPERATIONAL_60'
  const filters = { purpose, startTime: params.get('start') ? Number(params.get('start')) : undefined, endTime: params.get('end') ? Number(params.get('end')) : undefined }
  const laneRun = useLaneRun(runId)
  const network = useResearchDataset(runId, 'network', filters)
  const evaluation = useResearchDataset(runId, 'evaluation', filters)
  const chosen = network.data?.items.find(r => windowId(r) === params.get('window')) ?? network.data?.items.at(-1)
  const detailFilters = { purpose, startTime: chosen?.startTime, endTime: chosen?.endTime }
  const allIntersections = useResearchDataset(runId, 'intersections', filters, Boolean(chosen))
  const allDirections = useResearchDataset(runId, 'directions', filters, Boolean(chosen))
  const intersection = params.get('intersection') ?? ''
  const direction = params.get('direction') ?? ''
  const intersections = allIntersections.data?.items.filter(r => chosen && windowId(r) === windowId(chosen)) ?? []
  const directions = allDirections.data?.items.filter(r => chosen && windowId(r) === windowId(chosen) && r.scopeId.split('/')[0] === intersection) ?? []
  const cycle = at(selected?.metadata, 'manifest', 'measurement', 'fixed_cycle_sec')
  const lanes = useResearchDataset(runId, 'lanes', { ...detailFilters, intersectionId: intersection || undefined, directionId: direction || undefined }, Boolean(chosen))
  const movements = useResearchDataset(runId, 'movements', { ...detailFilters, intersectionId: intersection || undefined, directionId: direction || undefined }, Boolean(chosen))
  const queries = [network, evaluation, allIntersections, allDirections, lanes, movements]
  const hasError = queries.find(q => q.isError)
  const mismatch = queries.some(q => q.data && selected && !samePublication(q.data.publication, selected.publication))
  const activeRun: ResearchRun | undefined = selected
  const rows = (queries.flatMap(q => q.data?.items ?? []))
  const missingOfficial = purpose === 'OFFICIAL' && !chosen
  const technicalLanes = (lanes.data?.items ?? []).map(technicalRow)
  const technicalMovements = (movements.data?.items ?? []).map(technicalRow)
  const engineeringRows = [...technicalLanes, ...technicalMovements]
  const stopLanes = technicalLanes.filter(r => Object.keys(object(at(r.details, 'engineering', 'lane_parameters'))).length)
  const qualifiedLanes = stopLanes.filter(r => r.metrics.saturation_flow_pcu_h?.value !== null && r.metrics.saturation_flow_pcu_h?.value !== undefined)
  const qualifiedMovements = movements.data?.items.filter(r => typeof r.metrics.saturation_flow_pcu_h?.value === 'number') ?? []
  const validCapacity = stopLanes.filter(r => typeof r.metrics.capacity_pcu_h?.value === 'number')
  const validLos = stopLanes.filter(r => r.metrics.los?.value !== null && r.metrics.los?.value !== undefined)
  const signalRow = !intersection ? chosen : direction
    ? directions.find(r => r.scopeId === intersection + '/' + direction)
    : intersections.find(r => r.scopeId === intersection)
  const strategies = [...new Set((catalog.data ?? []).map(r => at(r.metadata, 'manifest', 'control_mode')).filter(v => typeof v === 'string'))] as string[]
  return <div className="ops-page research-page">
    <PageHeader title="Traffic analytics" description="Số liệu Gold đang cập nhật hoặc đã chốt, kèm cơ sở đánh giá theo TCCS. Chọn một lượt mô phỏng để xem các khoảng dữ liệu đã công bố." meta={<PurposeBanner purpose={purpose} />} actions={<button className="research-button" onClick={() => { void client.invalidateQueries({ queryKey: ['research'] }); void client.invalidateQueries({ queryKey: ['research-runs'] }) }}><RefreshCw size={15} />Làm mới dữ liệu</button>} />
    <p className="research-context">Mô phỏng đang chạy: {current.data?.simulationRunId ?? 'chưa xác định'} · {viText(current.data?.status)} · Lượt mô phỏng lịch sử đang chọn: {runId || 'chưa chọn'}. Lượt chạy mới không thay thế lựa chọn này.</p>
    <button className="research-button" disabled={!current.data?.simulationRunId} onClick={() => set({ run: current.data?.simulationRunId ?? '', purpose: 'OPERATIONAL_60', condition: '', strategy: '', start: '', end: '', window: '', intersection: '', direction: '' })}>Dùng lượt đang chạy · phân tích vận hành</button>
    <Panel><div className="research-filters">
      <label>Điều kiện giao thông<select value={condition} onChange={e => set({ condition: e.target.value, run: '', intersection: '', direction: '', window: '' })}><option value="">Tất cả điều kiện</option>{CONDITIONS.map(c => <option key={c} value={c}>{viText(c)}</option>)}</select></label>
      <label>Chiến lược điều khiển<select value={strategy} onChange={e => set({ strategy: e.target.value, run: '', intersection: '', direction: '', window: '' })}><option value="">Tất cả chiến lược</option>{strategies.map(s => <option key={s} value={s}>{viText(s)}</option>)}</select></label>
      <label className="research-run-filter">Lượt mô phỏng<select value={runId} onChange={e => set({ run: e.target.value, intersection: '', direction: '', window: '' })}>{!runs.length && <option value="">Chưa có lượt mô phỏng</option>}<RunOptions runs={runs} /></select></label>
      <label>Loại phân tích<select value={purpose} onChange={e => set({ purpose: e.target.value, window: '' })}>{PURPOSES.map(p => <option key={p} value={p}>{viText(p)}</option>)}</select></label>
      <label>Khoảng xem chi tiết kỹ thuật<select value={chosen ? windowId(chosen) : ''} onChange={e => set({ window: e.target.value })}>{!chosen && <option value="">Chưa có khoảng dữ liệu</option>}{network.data?.items.map(r => <option key={windowId(r)} value={windowId(r)}>[{r.startTime}, {r.endTime}) s · {r.endTime - r.startTime}s</option>)}</select></label>
      <label>Từ (giây mô phỏng)<input type="number" min="0" value={params.get('start') ?? ''} placeholder="Tất cả" onChange={e => set({ start: e.target.value, window: '' })} /></label>
      <label>Đến (giây mô phỏng)<input type="number" min="0" value={params.get('end') ?? ''} placeholder="Tất cả" onChange={e => set({ end: e.target.value, window: '' })} /></label>
    </div></Panel>
    {laneRun && <LaneHeatmap key={runId} run={laneRun} start={filters.startTime} end={filters.endTime} />}
    {laneRun && selected?.metadata.publication_stage === 'INTERRUPTED_PREFIX' &&
      <p className="research-context">Gold gốc bị gián đoạn tại {text(selected.metadata.actual_cutoff)} s. Heatmap LOS phía trên dùng tệp SUMO của cùng lượt, không bù dữ liệu thiếu cho các biểu đồ khác.</p>}
    {catalog.isLoading ? <DataNotice state="loading" title="Đang tải danh sách lượt mô phỏng" description="Đang tải thông tin kết quả Gold qua máy chủ." /> : catalog.isError ? <DataNotice state="error" title="Không tải được danh sách lượt mô phỏng" description="Kiểm tra cấu hình Analytics của Spring và kết nối ClickHouse, sau đó làm mới dữ liệu." /> : !runs.length ? <DataNotice state="empty" title="Chưa có lượt mô phỏng phù hợp với bộ lọc" description="Gold công bố các khoảng đo đã kết thúc sau giai đoạn khởi động và chốt kết quả theo thời điểm dừng thực tế. Danh sách tự cập nhật mỗi 15 giây." /> : <>
      <PublicationNotice run={activeRun} />
      {hasError ? <DataNotice state="error" title="Không truy vấn được dữ liệu phân tích" description={'Không tải được dữ liệu. Kiểm tra kết nối và khoảng đã chọn, sau đó làm mới.'} /> : mismatch ? <DataNotice state="warning" title="Phiên bản kết quả đã thay đổi" description="Làm mới để xem cùng một phiên bản kết quả. Dữ liệu thuộc các phiên bản khác nhau được tạm ẩn." /> : network.isLoading ? <DataNotice state="loading" title="Đang tải số liệu Gold" description="Giữ nguyên trạng thái thiếu dữ liệu, chất lượng và ranh giới khoảng đo gốc." /> : activeRun?.publication.status !== 'PUBLISHED' ? null : missingOfficial ? <DataNotice state="warning" title="Chưa có đánh giá chính thức" description={`${evaluation.data?.items.flatMap(r => Object.values(r.metrics).flatMap(m => m.reasons)).filter((v, i, a) => a.indexOf(v) === i).map(reason).join(' · ') || 'Chưa có khoảng đánh giá chính thức đủ điều kiện.'} Thời điểm chốt thực tế ${text(selected?.metadata.actual_cutoff)} s; khởi động ${text(at(selected?.metadata, 'manifest', 'measurement', 'warmup_duration'))} s. Kết quả chẩn đoán và vận hành không được dùng thay cho đánh giá chính thức.`} action={<button className="research-button" onClick={() => set({ purpose: 'DIAGNOSTIC', window: '' })}>Xem kết quả chẩn đoán</button>} /> : !chosen ? <DataNotice state="empty" title="Chưa có khoảng dữ liệu phù hợp" description="Chọn khoảng thời gian hoặc loại phân tích khác. Các khoảng đo được giữ nguyên theo kết quả đã công bố." /> : <>
        {allDirections.isLoading || allIntersections.isLoading
          ? <DataNotice state="loading" title="Đang tổng hợp theo hướng" description="Đang tải các khoảng đo đã công bố." />
          : <TrafficOverview hasLaneHeatmap={!!laneRun?.windows.length} network={network.data?.items ?? []} directions={allDirections.data?.items ?? []}
              intersections={allIntersections.data?.items ?? []} cycle={typeof cycle === 'number' ? cycle : undefined}
              selectedWindow={windowId(chosen)}
              scope={[intersection, direction].filter(Boolean).join('/')}
              select={(id, window) => {
                const [node, arm = ''] = id.split('/')
                set({ intersection: node, direction: arm, ...(window ? { window } : {}) })
              }} />}

        <details><summary className="research-button">Xem số liệu kỹ thuật · [{chosen.startTime}, {chosen.endTime}) s</summary>
        <div className="research-context"><span>Khoảng [{chosen.startTime}, {chosen.endTime}) s</span><span>Độ bao phủ dữ liệu {text(chosen.metrics.valid_queue_coverage_pct?.value)}%</span><span>{intersections.length} giao lộ được theo dõi</span><span>Hàng chờ tổng hợp theo thời gian và làn được theo dõi; tốc độ trong vùng đo</span></div>
        {rows.filter(r => windowId(r) === windowId(chosen)).some(r => Object.values(r.metrics).some(m => m.status === 'PARTIAL')) && <DataNotice state="warning" title="Khoảng này có dữ liệu chưa đầy đủ" description="Có thể thiếu mẫu đo, hàng chờ vượt vùng đo hoặc lượt qua vạch chưa xác định. Xem chú thích từng giá trị để biết nguyên nhân." />}
        </details>
        <details><summary className="research-button">Xu hướng chung của vùng giám sát · toàn khoảng đã lọc</summary>
        {!purpose.startsWith('OPERATIONAL') ? <p className="research-empty">Chọn Vận hành · 60 giây hoặc Vận hành · 300 giây để xem diễn biến theo thời gian.</p> : <div className="research-chart-grid">
          <ResearchTrend rows={network.data?.items ?? []} names={['average_queue_spatial_length_m']} title="Diễn biến hàng chờ" unit="m/làn theo dõi" />
          <ResearchTrend rows={network.data?.items ?? []} names={['average_density_veh_km_lane']} title="Mật độ xe toàn mạng" unit="xe/km/làn" />
          <ResearchTrend rows={network.data?.items ?? []} names={[chosen.metrics.time_weighted_speed_kmh ? 'time_weighted_speed_kmh' : 'average_speed_kmh']} title="Diễn biến tốc độ" unit="km/h" />
          <ResearchTrend rows={network.data?.items ?? []} names={['approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h']} title="Lưu lượng xe đến và xe qua vạch dừng" unit="xe/giờ" />
          <ResearchTrend rows={network.data?.items ?? []} names={['approach_arrival_flow_pcu_h', 'stop_line_served_flow_pcu_h']} title="Lưu lượng xe con quy đổi qua ranh giới đo" unit="PCU/giờ" />
          <ResearchTrend rows={network.data?.items ?? []} names={['stopped_vehicle_ratio_pct']} title="Tỷ lệ mẫu xe dừng" unit="%" />
        </div>}
        </details>
        <details open><summary className="research-button">Đối chiếu giao lộ và làn · [{chosen.startTime}, {chosen.endTime}) s</summary>
        <ResearchTable title={`So sánh giao lộ · riêng khoảng [${chosen.startTime}, ${chosen.endTime}) s`} rows={intersections} names={['average_queue_spatial_length_m', 'average_queued_vehicle_count', 'average_speed_kmh', 'approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h', 'approach_arrival_flow_pcu_h', 'observed_residual_queue_veh']} onSelect={r => set({ intersection: r.scopeId, direction: '' })} />
        <div className="research-filters research-detail-filters"><label>Giao lộ<select aria-label="Giao lộ xem chi tiết" value={intersection} onChange={e => set({ intersection: e.target.value, direction: '' })}><option value="">Tất cả giao lộ được theo dõi</option>{intersections.map(r => <option key={r.scopeId} value={r.scopeId}>{viScope(r.scopeId)}</option>)}</select></label><label>Hướng vào<select value={direction} disabled={!intersection} onChange={e => set({ direction: e.target.value })}><option value="">Tất cả hướng vào</option>{directions.map(r => <option key={r.scopeId} value={r.scopeId.split('/')[1]}>{viText(r.scopeId.split('/')[1])}</option>)}</select></label></div>
        {intersection && <><div className="research-chart-grid"><DirectionChart rows={directions} names={['approach_arrival_flow_veh_h', 'stop_line_served_flow_veh_h']} title={`${intersection} · lưu lượng theo hướng`} unit="xe/giờ" /><DirectionChart rows={directions} names={['average_queue_spatial_length_m']} title={`${intersection} · hàng chờ quan sát theo hướng vào`} unit="m/làn theo dõi" /></div>
          <VehicleComposition rows={directions} />
          <ResearchTable title={`${intersection} · chi tiết theo hướng`} rows={directions} names={['average_queue_spatial_length_m', 'average_speed_kmh', 'approach_arrival_flow_pcu_h', 'stop_line_served_flow_pcu_h', 'observed_residual_queue_veh']} onSelect={r => set({ direction: r.scopeId.split('/')[1] })} />
        </>}
        <Panel><PanelHeader title="Thời gian phục vụ thực tế của tín hiệu" description="Tổng thời gian quan sát trên các liên kết điều khiển, tính bằng liên kết·giây" /><SignalService row={signalRow} /></Panel>
        <MetricSummary rows={[chosen]} names={['approach_arrival_flow_pcu_h', 'stop_line_served_flow_pcu_h', 'intersection_departure_flow_pcu_h']} />
        <details className="research-evidence"><summary>Cơ sở tính toán · [{chosen.startTime}, {chosen.endTime}) s</summary>
        <p>Độ trễ F.5 (giây/xe) = C(1 − f)² / [2(1 − q/S)] + 3600 N<sub>GE</sub> / (fS). C là chu kỳ thực đo phù hợp với cấu hình, f = (xanh + 1 giây) / C. S là dòng bão hòa theo hình học làn.</p>
        <p>Trong T = n × C giây, lượng đến Q ước tính bằng số xe qua vạch cộng biến thiên số xe trên làn, quy đổi theo loại xe. q = 3600 Q / T (PCU/giờ). Mức bão hòa g = q / (f S).</p>
        <p>F.6 dùng bảng trung bình trong T, với m<sub>max</sub> = xanh thực tế × S / 3600 và m<sub>tb</sub> = Q / n (PCU/chu kỳ). Hàng chờ ở chu kỳ cuối được trình bày riêng để đối chiếu.</p>
        <p>N<sub>GE</sub> = 0 khi g ≤ 0,65. Tại g = 0,9, 1 và 1,2, ba giá trị lần lượt là 1 / (0,26 + m<sub>tb</sub> / 150), 0,3476 √m<sub>max</sub> × n<sup>0,565</sup> và 0,1 m<sub>max</sub> × n + 0,5. Nội suy tuyến tính giữa các mốc. Khi g &gt; 1,2, N<sub>GE</sub> = m<sub>max</sub> × (g − 1) × n / 2.</p>
        <p>Chỉ xét làn riêng được bảo vệ, chu kỳ cố định đầy đủ và 0 &lt; q &lt; S. Xếp LOS xe cơ giới theo Bảng 4 khi đủ tất cả các làn tại vạch dừng. Giao lộ lấy mức thấp nhất trong các làn. Dashboard áp dụng cùng quy tắc cho từng hướng vào.</p>
        <Panel><PanelHeader title="Điều kiện áp dụng đánh giá kỹ thuật theo TCCS" description="Mô hình dùng tham số hình học và giả định mô phỏng. Mở từng làn để xem tham số hoặc lý do thiếu kết quả." /><div className="research-coverage">
          <div><strong>{qualifiedMovements.length}/{movements.data?.items.length ?? 0}</strong><span>Tham chiếu dòng bão hòa theo hướng rẽ</span></div><div><strong>{qualifiedLanes.length}/{stopLanes.length}</strong><span>Giá trị dòng bão hòa theo làn</span></div><div><strong>{validCapacity.length}/{stopLanes.length}</strong><span>Số làn có kết quả năng lực thông hành</span></div><div><strong>{validLos.length}/{stopLanes.length}</strong><span>Số làn có kết quả mức phục vụ (LOS)</span></div>
        </div><p className="research-empty">{engineeringRows.length ? 'Khả năng tính toán phụ thuộc tỷ lệ xe trên làn dùng chung, hình học hướng rẽ, chu kỳ tín hiệu đầy đủ và điều kiện mô hình. Xem chi tiết từng dòng bên dưới.' : 'Chưa có đối tượng đủ điều kiện đánh giá kỹ thuật trong khoảng này.'}</p></Panel>
        <ResearchTable title="Số liệu và đánh giá theo làn" rows={technicalLanes} names={['average_queue_spatial_length_m', 'average_speed_kmh', 'saturation_flow_pcu_h', 'capacity_pcu_h', 'degree_of_saturation', 'model_delay_sec', 'los']} detail />
        <ResearchTable title="Phục vụ hướng rẽ và tham chiếu dòng bão hòa" rows={technicalMovements} names={['stop_line_served_flow_pcu_h', 'saturation_headway_sec', 'saturation_flow_pcu_h', 'capacity_pcu_h', 'degree_of_saturation', 'model_delay_sec', 'los']} detail />
        </details>
        </details>
      </>}
      <RunEvidence run={activeRun} />
    </>}
  </div>
}
