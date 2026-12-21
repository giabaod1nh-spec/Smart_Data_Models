import { at, type ResearchComparison as Comparison, type ResearchMetric } from '@/types/research'
import { LABELS, viText, viUnit } from './vi/presentation'
import { MetricValue } from './vi/ResearchUI'

const messages: Record<string, string> = {
  'Select two different runs': 'Chọn hai lượt mô phỏng khác nhau.',
  'Run and queue evaluation intervals do not match': 'Khoảng đánh giá hành trình và khoảng đo hàng chờ không trùng nhau.',
  'Lower completed-trip waiting/travel time accompanies a lower completion ratio. Inspect unfinished trips; this does not establish superiority.': 'Thời gian chờ hoặc thời gian hành trình giảm nhưng tỷ lệ hoàn thành cũng giảm. Cần xem các chuyến chưa hoàn thành trước khi kết luận.',
  'PARTIAL measurement quality is retained in this comparison.': 'Một số chỉ số chỉ có dữ liệu một phần.',
  'Provisional or interrupted source prefixes cannot be used as final official comparisons': 'Kết quả tạm thời hoặc dữ liệu trước gián đoạn chưa đủ điều kiện so sánh chính thức.',
  'Both runs must have a current PUBLISHED analytical result': 'Cả hai lượt phải có kết quả đã công bố còn hiệu lực.',
  'Select a Fixed-Time baseline and an Adaptive run': 'Chọn một lượt chu kỳ cố định và một lượt thích ứng.',
  'Both runs require complete official evaluation intervals': 'Cả hai lượt phải hoàn tất khoảng đánh giá chính thức.',
  'Published values are missing or invalid': 'Số liệu đã công bố bị thiếu hoặc không hợp lệ.',
  'Relative change is unavailable for a zero baseline': 'Không thể tính phần trăm thay đổi vì giá trị đối chứng bằng 0.',
}

const fields: Record<string, string> = {
  topology_digest: 'cấu trúc mạng đường', metric_definition_version: 'phiên bản định nghĩa chỉ số',
  actual_network_hash: 'tệp mạng đường', route_hash: 'tệp lộ trình', traffic_condition: 'điều kiện giao thông',
  demand_profile_identity: 'cấu hình nhu cầu giao thông', vehicle_composition_identity: 'cơ cấu phương tiện',
  sumo_seed: 'giá trị khởi tạo ngẫu nhiên của SUMO', demand_seed: 'giá trị khởi tạo nhu cầu',
  python_random_seed: 'giá trị khởi tạo ngẫu nhiên của Python', measurement_profile: 'cấu hình đo',
  observation_interval_sec: 'khoảng cách giữa các lần lấy mẫu', simulation_step_length: 'độ dài bước mô phỏng',
  warmup_duration: 'thời gian khởi động', evaluation_start: 'thời điểm bắt đầu đánh giá',
  evaluation_end: 'thời điểm kết thúc đánh giá', planned_cutoff: 'thời điểm chốt dự kiến',
  actual_cutoff: 'thời điểm chốt thực tế', route_generation_seed: 'giá trị khởi tạo lộ trình',
  route_generation: 'phương pháp tạo lộ trình',
}

export function comparisonMessage(message: string) {
  const prefix = 'A complete OFFICIAL run evaluation and matching network window are required for '
  if (message.startsWith(prefix)) return `Lượt ${message.slice(prefix.length)} cần có kết quả đánh giá chính thức và số liệu toàn mạng cùng khoảng đo.`
  if (message.startsWith('Unknown comparison requirement: manifest.route_generation_seed;')) {
    return 'Thiếu thông tin để xác minh cách tạo lộ trình khi không dùng giá trị khởi tạo riêng. Hãy chạy lại hai lượt với cùng cấu hình.'
  }
  const match = /^(Unknown|Incompatible) comparison requirement: (.+)$/.exec(message)
  if (match) {
    const field = fields[match[2].split('.').pop() ?? ''] ?? match[2]
    return match[1] === 'Unknown' ? `Thiếu thông tin về ${field}.` : `Hai lượt khác nhau về ${field}.`
  }
  return messages[message] ?? message
}

const percentNumber = new Intl.NumberFormat('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

type Delta = Comparison['metrics'][number]
const preferences: Record<string, { lower: boolean; short: string }> = {
  average_waiting_time_sec: { lower: true, short: 'thời gian chờ' },
  average_queue_spatial_length_m: { lower: true, short: 'chiều dài hàng chờ' },
  average_travel_time_sec: { lower: true, short: 'thời gian hành trình' },
  throughput_veh_per_hour: { lower: false, short: 'lưu lượng hoàn thành hành trình' },
  completion_ratio_pct: { lower: false, short: 'tỷ lệ hoàn thành' },
}
function measured(metric: ResearchMetric): number | null {
  return ['AVAILABLE', 'PARTIAL'].includes(metric.status) && typeof metric.value === 'number'
    && Number.isFinite(metric.value) && metric.value >= 0 ? metric.value : null
}
export function comparisonOutcome(delta: Delta) {
  const preference = preferences[delta.metric]
  const fixed = measured(delta.fixed), adaptive = measured(delta.adaptive)
  const partial = delta.fixed.status === 'PARTIAL' || delta.adaptive.status === 'PARTIAL'
  if (!preference || fixed === null || adaptive === null) return { tone: 'neutral', label: 'Chưa thể so sánh', partial, fixed, adaptive }
  const difference = adaptive - fixed
  if (difference === 0) return { tone: 'neutral', label: 'Hai giá trị bằng nhau', partial, fixed, adaptive }
  const better = preference.lower ? difference < 0 : difference > 0
  const movement = difference < 0 ? 'giảm' : 'tăng'
  const percent = delta.improvementPct !== null && Number.isFinite(delta.improvementPct)
    ? ` ${percentNumber.format(Math.abs(delta.improvementPct))}%` : ''
  return { tone: better ? 'better' : 'worse', label: `Thích ứng ${movement}${percent}`, partial, fixed, adaptive }
}

export function ResearchComparison({ comparison }: { comparison: Comparison }) {
  const outcomes = comparison.metrics.map(delta => ({ delta, outcome: comparisonOutcome(delta) }))
  const traffic = outcomes.filter(({ delta }) => delta.metric !== 'completion_ratio_pct')
  const favorable = traffic.filter(({ outcome }) => outcome.tone === 'better').map(({ delta }) => preferences[delta.metric].short)
  const unfavorable = traffic.filter(({ outcome }) => outcome.tone === 'worse').map(({ delta }) => preferences[delta.metric].short)
  const partial = outcomes.some(({ outcome }) => outcome.partial)
  return <>
    <section className="research-comparison-verdict" aria-label="Cách đọc kết quả so sánh">
      <p className="research-comparison-eyebrow">Kết quả của hai lượt đã chọn</p>
      <h3>{favorable.length && unfavorable.length ? 'Điều khiển thích ứng cải thiện một số chỉ số nhưng làm giảm hiệu quả ở các chỉ số khác.'
        : favorable.length ? 'Điều khiển thích ứng có kết quả tốt hơn trong cặp thử nghiệm này.'
          : unfavorable.length ? 'Điều khiển theo chu kỳ cố định có kết quả tốt hơn trong cặp thử nghiệm này.' : 'Chưa xác định được chiến lược nào hiệu quả hơn.'}</h3>
      {favorable.length > 0 && <p><strong>Điều khiển thích ứng tốt hơn về</strong> {favorable.join(', ')}.</p>}
      {unfavorable.length > 0 && <p><strong>Chu kỳ cố định tốt hơn về</strong> {unfavorable.join(', ')}.</p>}
      <p className="research-comparison-caveat">Kết quả chỉ áp dụng cho kịch bản và các giá trị khởi tạo ngẫu nhiên của hai lượt này.
        {partial && ' Nếu hàng chờ chỉ có dữ liệu một phần, mức giảm là ước tính từ các mẫu quan sát được.'}
        {' '}Thời gian chờ và thời gian hành trình chỉ tính trên các chuyến đã hoàn thành. Cần xem thêm tỷ lệ hoàn thành và số chuyến còn dang dở.</p>
    </section>
    <div className="research-cohort research-comparison-cohorts">
      {([{ label: 'Chu kỳ cố định', counts: comparison.fixedCohort }, { label: 'Thích ứng', counts: comparison.adaptiveCohort }]).map(({ label, counts }) =>
        <div key={label}><strong>{label}</strong><span>Số xe yêu cầu {viText(at(counts, 'requested_vehicles'))} · Hoàn thành {viText(at(counts, 'completed_trips'))} · Chưa hoàn thành {viText(at(counts, 'unfinished_trips'))}</span></div>)}
    </div>
    <div className="research-comparison-bars">{outcomes.map(({ delta, outcome }) => {
      const preference = preferences[delta.metric]
      const maximum = Math.max(outcome.fixed ?? 0, outcome.adaptive ?? 0)
      const difference = outcome.fixed !== null && outcome.adaptive !== null ? outcome.adaptive - outcome.fixed : null
      return <section className="research-comparison-metric" key={delta.metric} aria-label={LABELS[delta.metric] ?? delta.metric}>
        <div className="research-comparison-heading"><h3>{LABELS[delta.metric] ?? delta.metric}</h3>
          <span className="research-comparison-preference">{preference ? (preference.lower ? 'Càng thấp càng tốt ↓' : 'Càng cao càng tốt ↑') : viUnit(delta.unit)}</span></div>
        <p className="research-comparison-unit">{viUnit(delta.unit)}</p>
        {([{ label: 'Chu kỳ cố định', metric: delta.fixed, value: outcome.fixed, style: 'baseline' },
          { label: 'Thích ứng', metric: delta.adaptive, value: outcome.adaptive, style: 'policy' }]).map(({ label, metric, value, style }) =>
          <div className="research-comparison-line" key={label}>
            <span className="research-comparison-label">{label}</span>
            <div className="research-comparison-track" aria-hidden="true"><i className={`research-comparison-fill research-comparison-fill--${style}`}
              style={{ width: `${value !== null && maximum > 0 ? Math.max(0, Math.min(100, value / maximum * 100)) : 0}%` }} /></div>
            <div className="research-comparison-number"><MetricValue compact name={delta.metric} metric={metric} /></div>
          </div>)}
        <p className={`research-comparison-change research-comparison-change--${outcome.tone}`}>{outcome.label}
          {outcome.partial && <span className="research-comparison-quality"> · dữ liệu một phần</span>}</p>
        {delta.metric === 'completion_ratio_pct' && difference !== null && <p className="research-comparison-detail">{difference >= 0 ? '+' : ''}{percentNumber.format(difference)} điểm phần trăm. Tỷ lệ thay đổi ở trên được tính so với chu kỳ cố định.</p>}
        {outcome.tone !== 'neutral' && delta.improvementPct === null && <p className="research-comparison-detail">{delta.reason ? comparisonMessage(delta.reason) : 'Chưa tính được tỷ lệ thay đổi.'}</p>}
      </section>
    })}</div>
  </>
}
