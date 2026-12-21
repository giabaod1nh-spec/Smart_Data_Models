import { useId } from 'react'
import { at, object, type Purpose, type ResearchMetric, type ResearchRow, type ResearchRun } from '@/types/research'
import { DataNotice, Panel, PanelHeader, StatusPill } from '@/components/operations/OperationalUI'

import { DEFINITIONS, LABELS, formatValue, reason, viText, viScope, viUnit } from './presentation'
const text = viText

export function MetricValue({ metric, name, compact = false }: { metric?: ResearchMetric; name: string; compact?: boolean }) {
  const id = useId()
  return <span className={`research-value ${metric?.status === 'PARTIAL' ? 'is-partial' : ''}`}>
    <span aria-describedby={id} tabIndex={0}>{name === 'los' && metric?.value ? metric.value : formatValue(metric)}{!compact && metric && <small> {viUnit(metric.unit)}</small>}</span>
    {metric?.status === 'PARTIAL' && <span className="research-partial-label" title={metric.reasons.map(reason).join(' ')}>Dữ liệu một phần
      {compact && metric.reasons.length > 0 && <small className="ta-reasons">{metric.reasons.map(reason).join(' ')}</small>}
    </span>}
    {(formatValue(metric) === '—' || (!compact && metric?.status !== 'PARTIAL')) && <small>{viText(metric?.status ?? 'UNAVAILABLE')}</small>}
    <span id={id} className="research-help" role="tooltip">{DEFINITIONS[name] ?? LABELS[name] ?? name}<br />
      {metric ? `${viText(metric.population)} · ${viUnit(metric.unit)}` : 'Chưa có số liệu tổng hợp cho đối tượng này.'}
      {metric?.reasons.map(r => <span key={r}><br />{reason(r)}</span>)}
      {metric?.denominator !== null && metric?.denominator !== undefined && <span><br />Tử số: {text(metric.numerator)} · mẫu số: {text(metric.denominator)}</span>}
    </span>
  </span>
}
export function MetricSummary({ rows, names }: { rows: Array<ResearchRow | undefined>; names: string[] }) {
  return <div className="research-instruments">{names.map(name => {
    const metric = rows.find(r => r?.metrics[name])?.metrics[name]
    return <div key={name}><span>{LABELS[name] ?? name}</span><MetricValue name={name} metric={metric} /></div>
  })}</div>
}
export function RunOptions({ runs }: { runs: ResearchRun[] }) {
  return <>{runs.map(r => <option key={r.publication.runId} value={r.publication.runId}>{r.publication.runId} · {viText(at(r.metadata, 'manifest', 'control_mode'))} · {viText(r.publication.status)}{r.metadata.publication_stage ? ` · ${viText(r.metadata.publication_stage)}` : ''}</option>)}</>
}
export function PublicationNotice({ run }: { run: ResearchRun | undefined }) {
  if (!run) return null
  if (run.publication.status === 'PUBLISHED') {
    const stage = run.metadata.publication_stage
    if (stage === 'PROVISIONAL') return <DataNotice state="warning" title="Kết quả đang cập nhật · tạm thời" description={`Gold đã công bố số liệu đến giây mô phỏng ${text(run.metadata.actual_cutoff)} s. Các khoảng đo đã kết thúc được cập nhật khi mô phỏng đang chạy. Tổng kết hành trình và so sánh chính thức chờ chốt kết quả.`} />
    if (stage === 'INTERRUPTED_PREFIX') return <DataNotice state="warning" title="Thu thập bị gián đoạn · giữ lại số liệu đã có" description={`Hiển thị phần dữ liệu nguồn liên tục đã xác nhận đến ${text(run.metadata.actual_cutoff)} s. Thu thập chưa hoàn tất; tổng kết hành trình còn thiếu sẽ không được ước lượng. Đây là kết quả chẩn đoán và vận hành.`} />
    if (stage === 'STOPPED_FINAL') return <DataNotice state="warning" title="Lượt chạy đã dừng · kết quả chốt theo thời điểm thực tế" description={`Số liệu được chốt đến ${text(run.metadata.actual_cutoff)} s. Chọn kết quả Chẩn đoán hoặc Vận hành. Thực nghiệm đánh giá chính thức đã dừng sớm.`} />
    return null
  }
  const descriptions: Record<string, string> = {
    WAITING_FOR_RUN_COMPLETION: 'Mô phỏng chưa đến trạng thái kết thúc được hỗ trợ.',
    WAITING_FOR_SILVER: 'Đang chờ chuỗi số liệu liên tục được Silver xác nhận.',
    WARMING_UP: `Đang trong giai đoạn khởi động. Phân tích bắt đầu sau giây mô phỏng ${text(at(run.metadata, 'manifest', 'measurement', 'evaluation_start'))} s.`,
    WAITING_FOR_WINDOW: 'Đã hoàn tất khởi động. Đang chờ khoảng đo 60 giây đầu tiên kết thúc.',
    WAITING_FOR_MATERIALIZATION: 'Nguồn dữ liệu hoàn tất đang chờ Gold tự động tổng hợp.',
    MATERIALIZING: 'Gold đang tổng hợp dữ liệu. Kết quả chưa hoàn tất được tạm ẩn.',
    RETRYABLE_FAILURE: 'Gold gặp lỗi có thể thử lại; hệ thống sẽ thực hiện phục hồi theo giới hạn cấu hình.',
    PERMANENT_FAILURE: 'Gold không thể công bố phiên bản nguồn này. Xem nguyên nhân được báo cáo.',
    INELIGIBLE: 'Lượt chạy này chưa đủ điều kiện tổng hợp theo quy định hiện tại.',
    WRITING: 'Hệ thống Gold đang xử lý dữ liệu. Kết quả chưa hoàn tất được tạm thời ẩn.', REVOKED: 'Kết quả phân tích này đã bị thu hồi. Phiên bản cũ không được dùng thay thế.',
    INVALIDATED: 'Nguồn hoặc kết quả đã thay đổi. Gold sẽ đánh giá lại trước khi công bố kết quả hợp lệ mới.',
    NOT_MATERIALIZED: 'Lượt chạy chưa có kết quả Gold. Hệ thống tự công bố các khoảng phân tích đã kết thúc sau khởi động.',
  }
  return <DataNotice state="warning" title={`Trạng thái dữ liệu phân tích: ${viText(run.publication.status)}`} description={`${descriptions[run.publication.status] ?? ''} ${run.publication.reason ? reason(run.publication.reason) : ""}`.trim()} />
}
export function RunEvidence({ run }: { run: ResearchRun | undefined }) {
  if (!run) return null
  const m = run.metadata
  return <details className="research-evidence"><summary>Thông tin lượt mô phỏng, nhóm xe và tham số</summary><dl>
    {[
      ['Trạng thái mô phỏng', m.lifecycle_status ?? at(m, 'manifest', 'runStatus')], ['Trạng thái công bố kết quả', run.publication.status],
      ['Chiến lược điều khiển', at(m, 'manifest', 'control_mode')], ['Điều kiện giao thông', at(m, 'manifest', 'measurement', 'traffic_condition')],
      ['Thời điểm chốt thực tế', m.actual_cutoff], ['Khởi động (giây)', at(m, 'manifest', 'measurement', 'warmup_duration')],
      ['Giai đoạn công bố', m.publication_stage], ['Mốc lô dữ liệu nguồn', m.source_through_batch],
      ['Thu thập cuối lượt hoàn tất', at(m, 'completeness', 'terminal_complete') ?? at(m, 'completeness', 'status')],
      ['Khoảng đánh giá chính thức (giây)', `${text(at(m, 'manifest', 'measurement', 'evaluation_start'))}–${text(at(m, 'manifest', 'measurement', 'evaluation_end'))}`],
      ['Phiên bản định nghĩa chỉ số', m.metric_definition_version], ['Mã định danh cấu trúc mạng', m.topology_digest], ['Mã định danh tuyến đường', at(m, 'manifest', 'route_hash')],
      ['Hạt giống tạo nhu cầu', at(m, 'manifest', 'demand_seed')], ['Cấu hình đo lường', at(m, 'manifest', 'measurement', 'measurement_profile')],
      ['Cấu hình tham số kỹ thuật', at(m, 'engineering_parameter_profile', 'profile_id')], ['Phiên bản', run.publication.revision], ['Mã định danh kết quả', run.publication.resultId],
    ].map(([label, value]) => <div key={String(label)}><dt>{String(label)}</dt><dd>{viText(value)}</dd></div>)}
  </dl><p>Nhóm tốc độ thiết kế và độ dốc bằng phẳng là giả định mô hình, chưa được hiệu chuẩn bằng khảo sát thực tế. Bề rộng làn mặc định của SUMO chưa phải số đo khảo sát. Loại phương tiện được phân nhóm theo quy ước nghiên cứu.</p>
  <pre>{JSON.stringify(object(m.engineering_parameter_profile), null, 2)}</pre></details>
}
export function CohortEvidence({ row }: { row?: ResearchRow }) {
  const counts = object(row?.details.counts)
  return <div className="research-cohort">{['requested_vehicles', 'inserted_vehicles', 'completed_trips', 'unfinished_trips', 'pending_requests'].map(k => <div key={k}><span>{reason(k)}</span><strong>{text(counts[k])}</strong></div>)}</div>
}
export function EngineeringDetails({ row }: { row: ResearchRow }) {
  const engineering = object(row.details.engineering)
  const delay = row.metrics.model_delay_sec
  const evidence = delay?.evidence
  const inputs = { cycle_sec: 'Chu kỳ (s)', green_sec: 'Xanh (s)', green_ratio: 'Tỷ lệ xanh hữu hiệu',
    cycles: 'Số chu kỳ', demand_pcu_h: 'Lưu lượng đến ước tính (PCU/h)', saturation_pcu_h: 'Dòng bão hòa (PCU/h)',
    degree: 'Mức bão hòa g', demand_pcu: 'Lượng đến Q (PCU)', m_max_pcu: 'Tối đa thoát trong pha xanh (PCU)',
    m_tb_pcu: 'Đến trung bình mỗi chu kỳ (PCU)', residual_pcu: 'Tồn cuối xanh trung bình F.6 dùng tính trễ (PCU)',
    last_cycle_residual_pcu: 'Tồn cuối xanh ước tính tại chu kỳ cuối (PCU)',
    base_sec: 'Trễ cơ bản (s/xe)', congestion_sec: 'Trễ do tắc nghẽn (s/xe)' }
  const params = object(engineering.movement_parameters ?? engineering.lane_parameters)
  return <div className="research-engineering-detail"><p>{text(engineering.method)} · {text(engineering.saturation_scope)} · {text(engineering.parameter_profile)}</p>
    {Array.isArray(engineering.window_conditions) && <p>Điều kiện trong khoảng đo · {engineering.window_conditions.map(viText).join(' → ')}</p>}
    {delay?.status === 'AVAILABLE' && evidence && <dl>{Object.entries(inputs).map(([k, label]) =>
      <div key={k}><dt>{label}</dt><dd>{typeof evidence[k] === 'number' ? Number(evidence[k]).toLocaleString('vi-VN', {maximumFractionDigits: 3}) : '—'}</dd></div>)}</dl>}
    <dl>{['lane_id', 'outgoing_lane_id', 'movement_direction', 'shared_lane', 'lane_width_m', 'lane_width_source', 'design_speed_category', 'gradient_pct', 'gradient_source', 'turning_radius_m', 'f_b', 'f_r', 'f_d', 'saturation_headway_sec'].map(k => <div key={k}><dt>{reason(k)}</dt><dd>{viText(params[k])}</dd></div>)}</dl>
    <ul>{Object.entries(row.metrics).filter(([, m]) => m.reasons.length).map(([key, m]) => <li key={key}><strong>{LABELS[key] ?? reason(key)}:</strong> {m.reasons.map(reason).join(' · ')}</li>)}</ul>
  </div>
}
export function ResearchTable({ title, rows, names, onSelect, detail = false }: { title: string; rows: ResearchRow[]; names: string[]; onSelect?: (r: ResearchRow) => void; detail?: boolean }) {
  return <Panel><PanelHeader title={title} description={`${rows.length} bản ghi theo đối tượng đã công bố · chỉ số thiếu vẫn thể hiện điều kiện áp dụng`} />
    {!rows.length ? <p className="research-empty">Chưa có bản ghi phù hợp trong khoảng này.</p> : <div className="research-table-scroll"><table className="research-table"><thead><tr><th scope="col">Đối tượng</th>{names.map(n => <th key={n} scope="col">{LABELS[n] ?? reason(n)}</th>)}{detail && <th scope="col">Cơ sở đánh giá kỹ thuật</th>}</tr></thead><tbody>
      {rows.map(r => <tr key={`${viScope(r.scopeId)}-${r.startTime}-${r.endTime}`}><th scope="row">{onSelect ? <button className="research-link" onClick={() => onSelect(r)}>{viScope(r.scopeId)}</button> : r.scopeId}<small>[{r.startTime}, {r.endTime}) s</small></th>{names.map(n => <td key={n}><MetricValue compact name={n} metric={r.metrics[n]} /></td>)}
        {detail && <td><details><summary>Xem nguồn gốc số liệu</summary><EngineeringDetails row={r} /></details></td>}</tr>)}
    </tbody></table></div>}
  </Panel>
}
export function PurposeBanner({ purpose }: { purpose: Purpose }) {
  return <StatusPill tone={purpose === 'OFFICIAL' ? 'info' : 'warning'}>{purpose === 'DIAGNOSTIC' ? 'Chẩn đoán · chưa phải đánh giá chính thức' : viText(purpose)}</StatusPill>
}
