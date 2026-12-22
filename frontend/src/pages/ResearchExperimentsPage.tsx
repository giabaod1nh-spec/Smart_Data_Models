import { useState } from 'react'
import { demoPairs } from './experimentDemo'
import { viText } from '@/components/analytics/vi/presentation'
import { at, type ResearchRun } from '@/types/research'
import { PageHeader, Panel, PanelHeader } from '@/components/operations/OperationalUI'
import { ResearchComparison } from '@/components/analytics/ResearchComparison'
import '@/styles/research.css'

function condition(run: ResearchRun) {
  return viText(at(run.metadata, 'manifest', 'measurement', 'traffic_condition'))
}

const filters = [
  { side: 'fixed', label: 'Lượt đối chứng · chu kỳ cố định' },
  { side: 'adaptive', label: 'Lượt điều khiển thích ứng' },
] as const

export function ResearchExperimentsPage() {
  const [selected, setSelected] = useState(demoPairs[0])

  return <div className="ops-page research-page">
    <PageHeader
      title="Thử nghiệm điều khiển giao thông"
      description="So sánh điều khiển theo chu kỳ cố định với điều khiển thích ứng và xem kết quả theo 6 điều kiện giao thông."
    />
    <Panel>
      <PanelHeader
        title="So sánh điều khiển theo chu kỳ cố định và điều khiển thích ứng"
        description="420 giây · Seed 42"
      />
      <div className="research-filters">
        {filters.map(({ side, label }) => (
          <label key={side} className="research-run-filter">
            {label}
            <select value={selected[side].publication.runId} onChange={e => setSelected(demoPairs[e.target.selectedIndex])}>
              {demoPairs.map(pair => {
                const run = pair[side]
                const id = run.publication.runId
                return <option key={id} value={id}>
                  {id} · {condition(run)} · Seed {String(at(run.metadata, 'manifest', 'sumo_seed'))}
                </option>
              })}
            </select>
          </label>
        ))}
      </div>
      <ResearchComparison comparison={selected} />
    </Panel>
    <Panel>
      <PanelHeader title="Kết quả theo 6 điều kiện giao thông" description="6 cặp kịch bản" />
      <div className="research-condition-list">
        {demoPairs.map(({ fixed }) => (
          <div key={fixed.publication.runId}>
            <strong>{condition(fixed)}</strong>
            <span>Chu kỳ cố định · Thích ứng</span>
          </div>
        ))}
      </div>
    </Panel>
  </div>
}
