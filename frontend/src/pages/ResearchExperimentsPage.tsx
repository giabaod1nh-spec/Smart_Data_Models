import { useEffect } from 'react'
import { useCurrentRun } from '@/hooks/useCurrentRun'
import { CONDITIONS, DEFINITIONS, LABELS, PURPOSES, viText, reason } from '@/components/analytics/vi/presentation'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { useResearchComparison, useResearchDataset, useResearchRuns } from '@/api/researchApi'
import { at, samePublication, type Purpose } from '@/types/research'
import { DataNotice, PageHeader, Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { CohortEvidence, MetricSummary, MetricValue, PublicationNotice, PurposeBanner, RunEvidence, RunOptions } from '@/components/analytics/vi/ResearchUI'
import '@/styles/research.css'
import { ResearchComparison, comparisonMessage } from '@/components/analytics/ResearchComparison'

export function ResearchExperimentsPage() {
  const catalog = useResearchRuns()
  const current = useCurrentRun()
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  function set(values: Record<string, string>) { setParams(prev => { const next = new URLSearchParams(prev); Object.entries(values).forEach(([k, v]) => v ? next.set(k, v) : next.delete(k)); return next }) }
  const condition = params.get('condition') ?? ''
  const runs = (catalog.data ?? []).filter(r => r.publication.runId === params.get('run') || !condition || at(r.metadata, 'manifest', 'measurement', 'traffic_condition') === condition)
  const runId = params.get('run') ?? ''
  const defaultRunId = (runs.find(r => r.publication.status === 'PUBLISHED') ?? runs[0])?.publication.runId
  useEffect(() => {
    if (!params.get('run') && defaultRunId) setParams(prev => {
      if (prev.get('run')) return prev
      const next = new URLSearchParams(prev); next.set('run', defaultRunId); return next
    }, { replace: true })
  }, [defaultRunId, params, setParams])
  const run = runs.find(r => r.publication.runId === runId)
  const purpose: Purpose = PURPOSES.includes(params.get('purpose') as Purpose) ? params.get('purpose') as Purpose : 'OFFICIAL'
  const evaluation = useResearchDataset(runId, 'evaluation', { purpose })
  const network = useResearchDataset(runId, 'network', { purpose })
  const selectedWindow = params.get('window')
  const trip = evaluation.data?.items.find(r => `${r.startTime}:${r.endTime}` === selectedWindow) ?? evaluation.data?.items[0]
  const queue = network.data?.items.find(r => r.startTime === trip?.startTime && r.endTime === trip?.endTime)
  const fixedRuns = runs.filter(r => ['FIXED', 'FIXED_TIME'].includes(String(at(r.metadata, 'manifest', 'control_mode'))))
  const adaptiveRuns = runs.filter(r => at(r.metadata, 'manifest', 'control_mode') === 'ADAPTIVE')
  const fixed = params.get('fixed') ?? ''
  const defaultFixed = fixedRuns[0]?.publication.runId
  useEffect(() => {
    if (!params.get('fixed') && defaultFixed) setParams(prev => {
      if (prev.get('fixed')) return prev
      const next = new URLSearchParams(prev); next.set('fixed', defaultFixed); return next
    }, { replace: true })
  }, [defaultFixed, params, setParams])
  const adaptive = params.get('adaptive') ?? ''
  const comparison = useResearchComparison(fixed, adaptive)
  const comparisonCurrent = !comparison.data || (
    samePublication(comparison.data.fixed.publication, catalog.data?.find(r => r.publication.runId === fixed)?.publication)
    && samePublication(comparison.data.adaptive.publication, catalog.data?.find(r => r.publication.runId === adaptive)?.publication))
  const mismatch = (evaluation.data && network.data && !samePublication(evaluation.data.publication, network.data.publication)) ||
    (run && evaluation.data && !samePublication(run.publication, evaluation.data.publication))
  const officialUnavailable = purpose === 'OFFICIAL' && at(run?.metadata, 'official_evaluation_status') !== 'AVAILABLE'
  const failure = evaluation.error ?? network.error
  return <div className="ops-page research-page">
    <PageHeader title="Thử nghiệm điều khiển giao thông" description="Đánh giá bốn chỉ số giao thông và tỷ lệ hoàn thành hành trình trước khi so sánh hai chiến lược điều khiển." meta={<PurposeBanner purpose={purpose} />} actions={<button className="research-button" onClick={() => { void client.invalidateQueries({ queryKey: ['research'] }); void client.invalidateQueries({ queryKey: ['research-runs'] }); void client.invalidateQueries({ queryKey: ['research-comparison'] }) }}><RefreshCw size={15} />Làm mới dữ liệu</button>} />
    <p className="research-context">Mô phỏng đang chạy {current.data?.simulationRunId ?? 'chưa xác định'} · {viText(current.data?.status ?? 'UNAVAILABLE')} · Lượt mô phỏng đã chọn {runId || 'chưa chọn'}. Lượt chạy mới không thay thế lựa chọn này.</p>
    <button className="research-button" disabled={!current.data?.simulationRunId} onClick={() => set({ run: current.data?.simulationRunId ?? '', purpose: 'OPERATIONAL_60', condition: '', window: '' })}>Dùng lượt đang chạy · phân tích vận hành</button>
    <Panel><div className="research-filters"><label>Điều kiện giao thông<select value={condition} onChange={e => set({ condition: e.target.value, run: '', fixed: '', adaptive: '', window: '' })}><option value="">Tất cả điều kiện</option>{CONDITIONS.map(c => <option key={c} value={c}>{viText(c)}</option>)}</select></label>
      <label className="research-run-filter">Lượt mô phỏng<select value={runId} onChange={e => set({ run: e.target.value, window: '' })}>{!runs.length && <option value="">Chưa có lượt mô phỏng</option>}<RunOptions runs={runs} /></select></label>
      <label>Loại phân tích<select value={purpose} onChange={e => set({ purpose: e.target.value, window: '' })}>{PURPOSES.map(p => <option key={p} value={p}>{viText(p)}</option>)}</select></label>
      <label>Khoảng đánh giá<select value={trip ? `${trip.startTime}:${trip.endTime}` : ''} onChange={e => set({ window: e.target.value })}>{!trip && <option value="">Chưa có khoảng dữ liệu</option>}{evaluation.data?.items.map(r => <option key={r.startTime} value={`${r.startTime}:${r.endTime}`}>[{r.startTime}, {r.endTime}) s</option>)}</select></label>
    </div></Panel>
    {catalog.isLoading ? <DataNotice state="loading" title="Đang tải danh sách lượt mô phỏng" description="Đang kiểm tra tiến độ công bố và kết quả các lượt trước." /> : catalog.isError ? <DataNotice state="error" title="Không tải được danh sách lượt mô phỏng" description="Kiểm tra cấu hình Analytics của Spring và kết nối ClickHouse, sau đó làm mới dữ liệu." /> : !runs.length ? <DataNotice state="empty" title="Chưa có lượt mô phỏng phù hợp" description="Silver và Gold tự động xử lý các lượt mô phỏng đủ điều kiện." /> : <>
      <PublicationNotice run={run} />
      {failure ? <DataNotice state="error" title="Không tải được kết quả đánh giá" description="Kiểm tra kết nối với API phân tích rồi làm mới dữ liệu." /> : mismatch ? <DataNotice state="warning" title="Kết quả đã thay đổi trong lúc tải" description="Làm mới lượt đã chọn để xem dữ liệu cùng một lần công bố." /> : evaluation.isLoading || network.isLoading ? <DataNotice state="loading" title="Đang tải số liệu đánh giá" description="Đang đối chiếu dữ liệu hành trình và hàng chờ toàn mạng trong cùng khoảng đo." /> : run?.publication.status !== 'PUBLISHED' ? null : <>
        {officialUnavailable && <DataNotice state="warning" title="Chưa hoàn tất đánh giá chính thức" description={`${[...new Set(Object.values(trip?.metrics ?? {}).flatMap(m => m.reasons))].map(reason).join(' ') || reason(String(run?.metadata.official_evaluation_status ?? 'UNAVAILABLE'))} Chọn chế độ chẩn đoán để xem dữ liệu hiện có.`} action={<button className="research-button" onClick={() => set({ purpose: 'DIAGNOSTIC', window: '' })}>Xem kết quả chẩn đoán</button>} />}
        {purpose === 'OFFICIAL' && !officialUnavailable && trip && !queue && <DataNotice state="error" title="Thiếu số liệu hàng chờ cho kỳ đánh giá chính thức" description="Gold chưa công bố số liệu hàng chờ toàn mạng cho khoảng đánh giá này." />}
        <MetricSummary rows={[trip, queue]} names={['average_waiting_time_sec', 'average_queue_spatial_length_m', 'average_travel_time_sec', 'throughput_veh_per_hour']} />
        <Panel><PanelHeader title="Tỷ lệ hoàn thành hành trình" description="Thời gian trung bình chỉ tính trên các hành trình đã hoàn thành" /><div className="research-completion"><MetricValue name="completion_ratio_pct" metric={trip?.metrics.completion_ratio_pct} /><CohortEvidence row={trip} /></div>
          <p className="research-empty">Khi đánh giá thời gian chờ và thời gian hành trình, hãy xem cả số chuyến chưa hoàn thành. Nếu các xe bị chậm chưa tới đích vào lúc chốt dữ liệu, giá trị trung bình có thể thấp hơn thực tế.</p>
        </Panel>
        <MetricSummary rows={[trip, queue]} names={['average_time_loss_sec', 'average_departure_delay_sec', 'valid_queue_coverage_pct']} />
        <details className="research-evidence"><summary>Định nghĩa và cơ sở tính các chỉ số</summary><dl>{Object.entries(DEFINITIONS).map(([key, definition]) => <div key={key}><dt>{LABELS[key]}</dt><dd>{definition}</dd></div>)}</dl></details>
      </>}
      <RunEvidence run={run} />
    </>}
    <Panel><PanelHeader title="So sánh điều khiển theo chu kỳ cố định và điều khiển thích ứng" description="Chỉ so sánh hai lượt có kết quả đánh giá chính thức và cùng điều kiện thử nghiệm. Kết quả được trình bày riêng cho từng chỉ số." /><div className="research-filters">
      <label className="research-run-filter">Lượt đối chứng · chu kỳ cố định<select value={fixed} onChange={e => set({ fixed: e.target.value })}><option value="">Chọn lượt đối chứng</option><RunOptions runs={fixedRuns} /></select></label>
      <label className="research-run-filter">Lượt điều khiển thích ứng<select value={adaptive} onChange={e => set({ adaptive: e.target.value })}><option value="">{adaptiveRuns.length ? 'Chọn lượt điều khiển thích ứng' : 'Chưa có lượt điều khiển thích ứng'}</option><RunOptions runs={adaptiveRuns} /></select></label>
    </div>
      {!fixed || !adaptive ? <DataNotice state="empty" title="Chưa chọn đủ hai lượt để so sánh" description="Chọn một lượt chu kỳ cố định và một lượt thích ứng đã hoàn tất đánh giá chính thức. Hai lượt cần cùng nhu cầu giao thông, mạng đường, lộ trình, giá trị khởi tạo ngẫu nhiên, cách đo và thời điểm chốt dữ liệu." /> : comparison.isLoading ? <DataNotice state="loading" title="Đang kiểm tra điều kiện so sánh" description="Đang đối chiếu thông số của hai lượt mô phỏng." /> : comparison.isError ? <DataNotice state="error" title="Không tải được kết quả so sánh" description="Làm mới dữ liệu và kiểm tra xem cả hai lượt đã công bố kết quả chưa." /> : !comparisonCurrent ? <DataNotice state="warning" title="Dữ liệu so sánh đã thay đổi" description="Kết quả sẽ hiển thị sau khi hệ thống xác nhận dữ liệu mới của cả hai lượt." /> : comparison.data && !comparison.data.compatible ? <div className="research-comparison-blocked"><h3>Chưa đủ điều kiện so sánh chính thức</h3><ul>{comparison.data.reasons.map((r, i) => <li key={i}>{comparisonMessage(r)}</li>)}</ul></div> : comparison.data?.compatible && <>
        {comparison.data.warnings.map(w => <DataNotice key={w} state="warning" title="Lưu ý khi đọc kết quả" description={comparisonMessage(w)} />)}
        <ResearchComparison comparison={comparison.data} />
      </>}
    </Panel>
    <Panel><PanelHeader title="Kết quả theo 6 điều kiện giao thông" description="Chiến lược điều khiển và trạng thái đánh giá chính thức của từng lượt mô phỏng" /><div className="research-condition-list">{CONDITIONS.map(c => {
      const matching = (catalog.data ?? []).filter(r => at(r.metadata, 'manifest', 'measurement', 'traffic_condition') === c)
      return <div key={c}><strong>{viText(c)}</strong><span>{matching.length ? matching.map(r => `${viText(at(r.metadata, 'manifest', 'control_mode'))} · ${viText(r.metadata.official_evaluation_status)}`).join(', ') : 'Chưa có kết quả'}</span></div>
    })}</div></Panel>
  </div>
}
