import { useMemo, useState } from 'react'
import type { ResearchRow } from '@/types/research'
import { Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { ResearchTrend } from './ResearchCharts'
import { reason, viScope } from './presentation'
import { laneCoverage, laneName, qualifiedView, missingDelay, modelLabel, orderedBy, sortValue, type Order } from './trafficRange'
import { density, densityStats, duration, fmt, grade, grades, interval, delay, pooled, ranking, thresholds, value } from './trafficRange'
import './trafficOverview.css'

const colors = ['#46d8a1','#97d974','#f3d467','#ffa954','#fc7373','#df83bf','#64788c']
const badge = (g: number) => <b className="ta-grade" style={{ color: colors[g], background: colors[g]+'23' }}>{grades[g]}</b>
type Props = {
  hasLaneHeatmap?: boolean
  network: ResearchRow[]
  directions: ResearchRow[]
  intersections: ResearchRow[]
  scope: string
  selectedWindow: string
  cycle?: number
  select: (id: string, window?: string) => void
}

export function TrafficOverview({ hasLaneHeatmap, network, directions, intersections, scope, selectedWindow, cycle, select }: Props) {
  const [byNode, setByNode] = useState(false)
  const speed = network.some(r => r.metrics.time_weighted_speed_kmh) ? 'time_weighted_speed_kmh' : 'average_speed_kmh'
  const windows = useMemo(() => [...network].sort((a,b) => a.startTime - b.startTime), [network])
  const [mode, setMode] = useState<'full' | 'lanes' | undefined>()
  const qualifiedOnly = mode ? mode === 'lanes' : !directions.some(r => value(r, delay) != null)
    && directions.some(r => value(qualifiedView(r), delay) != null)
  const arms = useMemo(() => ranking(directions, speed, qualifiedOnly), [directions, speed, qualifiedOnly])
  const nodes = useMemo(() => ranking(intersections, speed, qualifiedOnly), [intersections, speed, qualifiedOnly])
  const [order, setOrder] = useState<Order>('delay')
  const list = orderedBy(byNode ? nodes : arms, order)
  const sorting = { delay: 'Ưu tiên vị trí có độ trễ cao nhất', density: 'Mật độ từ cao đến thấp', speed: 'Vận tốc từ thấp đến cao' }
  const worst = arms[0]
  const selected = list.find(s => s.id === (byNode ? scope.split('/')[0] : scope)) ?? list[0]
  const [detailNode, detailArm = ''] = selected?.id.split('/') ?? []
  const nodeIds = [...new Set([...nodes.map(n => n.id), ...arms.map(a => a.id.split('/')[0])])].sort()
  const armIds = arms.map(a => a.id).filter(id => id.startsWith(detailNode + '/')).sort()
  function selectDetail(node: string, arm: string) {
    const match = arms.find(a => a.id === node + '/' + arm)
    const target = match ?? nodes.find(n => n.id === node) ?? arms.find(a => a.id.startsWith(node + '/'))
    if (!target) return
    setByNode(!target.id.includes('/'))
    select(target.id)
  }
  const assessed = arms.filter(s => s.critical)
  const total = windows.reduce((sum,r) => sum + duration(r), 0)
  const stats = densityStats(windows)
  const coverage = pooled(windows, 'valid_density_coverage_pct', 100)
  const series = selected?.ordered ?? []
  const focus = selected?.byTime.get(selectedWindow)
  const peak = series.filter(r => value(r, delay) != null).sort((a,b) => value(b, delay)! - value(a, delay)!)[0]
  const last = series.at(-1)
  const latest = last && last.endTime === windows.at(-1)?.endTime ? value(last, delay) : undefined
  const peakDelay = peak && value(peak, delay)
  const hasDensity = network.some(r => r.metrics[density])
  const missing = [...new Set(series.flatMap(r => value(r, delay) == null ? [missingDelay(r)] :
    qualifiedOnly ? r.metrics[delay].reasons?.map(reason) ?? [] : []))]
  const ordering = <label className="ta-order">Sắp xếp theo
    <select value={order} onChange={e => setOrder(e.target.value as Order)}>
      <option value="delay">Độ trễ ↓</option><option value="density">Mật độ ↓</option><option value="speed">Vận tốc ↑</option>
    </select>
  </label>
  return <section className="ta-overview">
    <div className="research-context">
      <span>Toàn khoảng [{windows[0]?.startTime}, {windows.at(-1)?.endTime}) giây · {fmt(total)} giây đã công bố</span>
      <span>{nodes.length} giao lộ · {arms.length} hướng vào{cycle ? ' · FIXED ' + cycle + ' giây' : ''}</span>
      <span>Bao phủ đo mật độ {coverage == null ? '—' : fmt(coverage)+'%'} · {qualifiedOnly ? 'Có làn được xếp LOS ở' : 'Đã tính được LOS TCCS ở'} {assessed.length}/{arms.length} hướng</span>
    </div>
    <div className="ta-toolbar" role="group" aria-label="Phạm vi xếp mức phục vụ">
      <button type="button" aria-pressed={!qualifiedOnly} onClick={() => setMode('full')}>Đủ tất cả các làn</button>
      <button type="button" aria-pressed={qualifiedOnly} onClick={() => setMode('lanes')}>Chỉ các làn đủ điều kiện</button>
    </div>
    {qualifiedOnly && <p className="ta-note">Đang xem LOS của các làn đủ điều kiện, nhóm theo hướng hoặc giao lộ. Kết quả chưa đại diện cho toàn bộ vị trí. Số làn có thể thay đổi giữa các khoảng. Mật độ và vận tốc vẫn tính cho cả vị trí.</p>}
    <div className="ta-cards">
      <article><span>Mật độ xe trung bình</span><strong>{fmt(pooled(network, density))} <small>xe/km/làn</small></strong><small>Trung bình theo khoảng cao nhất · {fmt(stats.max)} xe/km/làn</small></article>
      <article><span>Vận tốc dòng xe</span><strong>{fmt(pooled(network, speed))} <small>km/h</small></strong><small>{speed === 'average_speed_kmh' ? 'Theo mẫu xe của lượt cũ' : 'Theo thời gian từng xe, kể cả xe dừng'}</small></article>
      <article><span>{qualifiedOnly ? 'LOS xấu nhất trong các làn đủ điều kiện' : 'LOS TCCS xấu nhất theo trung bình làn'}</span><strong>{badge(worst?.level ?? 6)} {worst?.critical && viScope(worst.id)}</strong><small>{worst?.critical ? laneName(worst) + ' · ' + fmt(worst.critical.mean) + ' giây/xe' : 'Chưa đủ dữ liệu theo làn'}</small></article>
      <article><span>{qualifiedOnly ? 'Hướng có làn từng ở mức E hoặc F' : 'Hướng có lúc ở mức E hoặc F'}</span><strong>{assessed.length ? assessed.filter(s => s.longest > 0).length + ' / ' + assessed.length : '—'}</strong><small>Trong số hướng có dữ liệu độ trễ</small></article>
    </div>
    {!hasDensity && <p className="ta-note">Lượt này chưa công bố mật độ. Chạy lượt mới sau khi cập nhật Gold và bộ thu SUMO để có đủ chỉ số.</p>}
    {!hasLaneHeatmap && <Panel>
      <PanelHeader title={qualifiedOnly ? 'Diễn biến LOS của các làn đủ điều kiện' : 'Diễn biến mức phục vụ theo thời gian'} description={sorting[order] + ' · Mỗi ô lấy độ trễ trung bình lớn nhất trong các làn trong khoảng đo. Xếp mức xe cơ giới theo Bảng 4 TCCS 24:2018.'} actions={ordering} />
      {!assessed.length && arms.length > 0 && <p className="ta-note">Chưa có hướng nào đủ điều kiện xếp LOS. Ví dụ {viScope(arms[0].id)} ở khoảng đầu · {missingDelay(arms[0].ordered[0])} Trỏ vào từng ô để xem lý do.</p>}
      <div className="ta-toolbar">
        <button type="button" aria-pressed={!byNode} onClick={() => setByNode(false)}>Hướng vào</button>
        <button type="button" aria-pressed={byNode} onClick={() => setByNode(true)}>Giao lộ</button>
        {grades.map((g,i) => <span key={g}>{badge(i)} {i === 6 ? 'Chưa xếp mức' : i === 5 ? '> 100' : '≤ ' + thresholds[i]}</span>)} giây/xe
      </div>
      <div className="ta-scroll">
        <table className="ta-heat"><thead><tr><th>Bắt đầu (s)</th>{windows.map(w => <th key={interval(w)}>{w.startTime}</th>)}<th>Tỷ trọng thời gian theo mức phục vụ</th></tr></thead>
          <tbody>{list.map(s => <tr key={s.id} data-active={selected?.id === s.id}>
            <th><button onClick={() => select(s.id)}>{viScope(s.id)}</button></th>
            {windows.map(w => {
              const row = s.byTime.get(interval(w))
              const n = row && value(row, delay)
              const g = grade(n)
              const label = viScope(s.id) + ' · [' + w.startTime + ', ' + w.endTime + ') s · ' +
                (!row || n == null ? missingDelay(row) : grades[g] + ' · ' + fmt(n) + ' giây/xe · ' + laneCoverage(row))
              return <td key={interval(w)}><button title={label} aria-label={label} aria-pressed={selected?.id === s.id && selectedWindow === interval(w)} onClick={() => select(s.id, interval(w))} style={{ background: colors[g]+'35', color: colors[g] }}>{grades[g]}</button></td>
            })}
            <td><div className="ta-bar">{grades.map((g,i) => {
              const pct = total ? 100 * (i === 6 ? total - s.assessed : s.times[i]) / total : 0
              return <span key={g} style={{ width: pct+'%', background: colors[i] }} title={g+' · '+fmt(total*pct/100)+' s · '+fmt(pct)+'%'} />
            })}</div><div className="ta-shares">{grades.map((g,i) => {
              const seconds = i === 6 ? total - s.assessed : s.times[i]
              return seconds > 1e-7 && total > 0 ? <span key={g}>{i === 6 ? 'Thiếu' : g} {fmt(seconds)} s ({fmt(100*seconds/total)}%)</span> : null
            })}</div></td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="ta-caption">Các ô bên trái xếp theo thời gian. Thanh bên phải cộng số giây theo từng mức A–F và phần thiếu dữ liệu. Trỏ vào ô xám để xem lý do.</p>
    </Panel>}
    <Panel>
      {hasLaneHeatmap && <div className="ta-toolbar">
        <button type="button" aria-pressed={!byNode} onClick={() => setByNode(false)}>Hướng vào</button>
        <button type="button" aria-pressed={byNode} onClick={() => setByNode(true)}>Giao lộ</button>
        <span>Xếp hạng theo Gold gốc · Không gồm ước tính mở rộng</span>
      </div>}
      <PanelHeader title={(qualifiedOnly ? 'Xếp hạng các làn đủ điều kiện theo ' : 'Xếp hạng ') + (byNode ? 'giao lộ' : 'hướng vào')} actions={ordering} description={sorting[order] + '. Tính trung bình độ trễ F.5 của từng làn theo lượng xe đến quy đổi (PCU), rồi chọn làn có độ trễ cao nhất. Chỉ xét các khoảng đủ điều kiện.'} />
      <div className="ta-scroll"><table className="research-table"><thead><tr>
        {['Vị trí',qualifiedOnly ? 'LOS của làn' : 'LOS TCCS','Độ trễ trung bình (giây/xe)','Thời gian có LOS (s)','Thời gian E/F (%)','E/F liên tục dài nhất (s)','Mật độ trung bình (xe/km/làn)','Vận tốc trung bình (km/h)','Làn có độ trễ cao nhất'].map(h => <th key={h}>{h}</th>)}
      </tr></thead><tbody>{list.map((s,i) => <tr key={s.id} data-active={selected?.id === s.id}>
        <td><button onClick={() => select(s.id)}>{sortValue(s, order) != null ? i+1+'. ' : ''}{viScope(s.id)}</button></td>
        <td title={s.critical ? undefined : missingDelay(s.ordered[0])}>{badge(s.level)}</td><td>{fmt(s.critical?.mean)}</td><td>{fmt(s.assessed)} / {fmt(total)}</td><td>{s.ef == null ? '—' : fmt(s.ef)+'%'}</td><td>{s.assessed ? fmt(s.longest)+' s' : '—'}</td>
        <td>{fmt(s.density)}</td><td>{fmt(s.speed)}</td><td>{laneName(s)}{qualifiedOnly && s.critical && <small>{s.critical.windows}/{windows.length} khoảng</small>}</td>
      </tr>)}</tbody></table></div>
      <p className="ta-caption">Thời gian E/F tính trên số giây có LOS. Mật độ và vận tốc dùng toàn bộ mẫu hợp lệ, kể cả khi chưa tính được LOS.</p>
    </Panel>
    {selected && <>
      <div className="ta-detail-header">
        <h3>Diễn biến chi tiết · {viScope(selected.id)}</h3>
        <label className="ta-order">Giao lộ
          <select aria-label="Giao lộ xem diễn biến" value={detailNode} onChange={e => selectDetail(e.target.value, detailArm)}>
            {nodeIds.map(id => <option key={id} value={id}>{viScope(id)}</option>)}
          </select>
        </label>
        <label className="ta-order">Hướng vào
          <select aria-label="Hướng vào xem diễn biến" value={detailArm} onChange={e => selectDetail(detailNode, e.target.value)}>
            {nodes.some(n => n.id === detailNode) && <option value="">Tất cả hướng vào</option>}
            {armIds.map(id => <option key={id} value={id.split('/')[1]}>{viScope(id.split('/')[1])}</option>)}
          </select>
        </label>
      </div>
      {focus && <div className="research-context">
        <span>Đang xem [{focus.startTime}, {focus.endTime}) s {badge(grade(value(focus,delay)))}</span>
        <span>Mật độ {fmt(value(focus,density))} xe/km/làn</span>
        <span>Vận tốc {fmt(value(focus,speed))} km/h</span>
        <span>Độ trễ {fmt(value(focus,delay))} giây/xe</span>
        <span>Hàng chờ quan sát cuối xanh {fmt(value(focus,'observed_residual_queue_veh'))} xe/làn</span>
      </div>}
      <details className="research-evidence">
        <summary>Chất lượng dữ liệu và cách tính độ trễ · {viScope(selected.id)}</summary>
        <p>Độ trễ là số giây trung bình mỗi xe mất thêm do tín hiệu và ùn tắc. F.5 cộng trễ cơ bản với trễ do hàng chờ cuối xanh ước tính theo F.6.</p>
        <p>Lượng xe đến ước tính bằng số xe qua vạch cộng chênh lệch số xe trên làn cuối và đầu khoảng, tính theo loại xe rồi quy đổi PCU. Cách ước tính này tính cả lượng xe tích lại và chịu ảnh hưởng của chuyển làn.</p>
        <p>Heatmap chọn làn có độ trễ cao nhất ở từng khoảng. Bảng xếp hạng tính trung bình có trọng số trên từng làn trước khi chọn làn có độ trễ cao nhất. Vì vậy LOS của bảng có thể khác ô xấu nhất.</p>
        <dl>
          <div><dt>Làn có độ trễ cao nhất · đếm từ phải theo chiều xe chạy</dt><dd>{laneName(selected)} · SUMO {selected.critical?.id ?? '—'}</dd></div>
          <div><dt>Lượng xe đến ước tính trên làn này trong các khoảng có LOS (PCU)</dt><dd>{fmt(selected.critical?.pcu)}</dd></div>
          <div><dt>Thời gian có mẫu độ trễ</dt><dd>{fmt(selected.assessed)} / {fmt(total)} giây</dd></div>
        </dl>
        {missing.map(message => <p key={message}>{message}</p>)}
      </details>
      {focus && <p className="ta-caption">Độ trễ F.5 · khoảng đang chọn · {modelLabel(focus)}{value(focus, delay) != null && ' · ' + laneCoverage(focus)}</p>}
      <p className="ta-note">{peak && peakDelay != null ? <>
        Độ trễ cao nhất trong khoảng [{peak.startTime}, {peak.endTime}) s đạt {fmt(peakDelay)} giây/xe, {qualifiedOnly ? 'LOS của làn' : 'LOS TCCS'} {grades[grade(peakDelay)]}. Mật độ {fmt(value(peak,density))} xe/km/làn, vận tốc {fmt(value(peak,speed))} km/h.
        {last && last !== peak && latest != null && <> Khoảng cuối [{last.startTime}, {last.endTime}) s đạt {fmt(latest)} giây/xe, {latest < peakDelay ? 'giảm ' + fmt(peakDelay-latest) + ' giây/xe so với đỉnh' : 'bằng đỉnh'}.</>}
      </> : 'Chưa đủ điều kiện tính độ trễ TCCS cho vị trí này. Vẫn có thể xem mật độ, vận tốc và hàng chờ khi có dữ liệu.'}</p>
      <div className="research-chart-grid">
        <ResearchTrend rows={series} names={['average_queued_vehicle_count']} title="Số xe dừng trung bình trong vùng đo" unit="xe/làn" />
        <ResearchTrend rows={series} names={['stopped_vehicle_ratio_pct']} title="Tỷ lệ mẫu xe dừng, kể cả xe chưa qua vạch" unit="%" />
        <ResearchTrend rows={series} names={[density]} title="Mật độ xe" unit="xe/km/làn" />
        <ResearchTrend rows={series} names={[speed]} title="Vận tốc dòng xe" unit="km/h" />
        <ResearchTrend rows={series} names={[delay]} title="Độ trễ trung bình cao nhất theo làn" unit="giây/xe" />
        <ResearchTrend rows={series} names={['approach_arrival_flow_veh_h','stop_line_served_flow_veh_h']} title="Xe đến và xe qua vạch dừng" unit="xe/giờ" />
        <ResearchTrend rows={series} names={['average_queue_spatial_length_m','p95_queue_spatial_length_m','maximum_queue_spatial_length_m']} title="Chiều dài hàng chờ" unit="m" />
        <ResearchTrend rows={series} names={['observed_residual_queue_veh']} title="Hàng chờ còn lại cuối pha xanh" unit="xe/làn" />
      </div>
    </>}
  </section>
}
