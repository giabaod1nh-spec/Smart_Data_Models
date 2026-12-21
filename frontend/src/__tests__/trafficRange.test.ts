import { describe, expect, it } from 'vitest'
import type { ResearchRow } from '@/types/research'
import { delay, density, grade, grades, pooled, ranking, summarize, technicalRow, value } from '../components/analytics/vi/trafficRange'

function row(start: number, seconds: number, pcu: number, span = 60): ResearchRow {
  const mean = pcu ? seconds / pcu : null
  return {
    scopeId: 'A/North', startTime: start, endTime: start + span,
    details: { los_assessment_valid_lane_count: pcu ? 1 : 0, los_assessment_expected_lane_count: 1 },
    metrics: {
      critical_lane_loss_sec: { value: 1, status: 'AVAILABLE', evidence: { samples: { l1: { seconds: 1, matched: 1 } } } },
      [delay]: { value: mean, status: pcu ? 'AVAILABLE' : 'UNAVAILABLE', reasons: [],
        evidence: { method: 'TCCS_F5_F6_PERIOD', lane_inputs: { l1: { delay_sec: mean, demand_pcu: pcu, arm: 'A/North' } } } },
      [density]: { numerator: seconds, denominator: pcu, value: mean },
    },
  } as unknown as ResearchRow
}

describe('Traffic analytics TCCS F.5–F.6', () => {
  it('uses inclusive upper thresholds and preserves missing values', () => {
    expect([0,20,35,50,70,100,100.01,undefined].map(n => grades[grade(n)]))
      .toEqual(['A','A','B','C','D','E','F','—'])
  })
  it('weights each lane by its demand before selecting the worst lane', () => {
    const rows = [row(0,110,1), row(60,90,9)]
    expect(pooled(rows,density)).toBe(20)
    expect(summarize(rows,'speed').critical?.mean).toBe(20)
    expect(summarize(rows,'speed').ef).toBe(50)
    for (const r of rows) {
      Object.assign(r.metrics[delay].evidence.lane_inputs as object,
        { l2: { delay_sec: 30, demand_pcu: 3, arm: 'A/North' } })
    }
    rows[1].metrics[delay].value = 30
    const summary = summarize(rows,'speed')
    expect(summary.critical?.id).toBe('l2')
    expect(summary.critical?.mean).toBe(30)
    expect(grades[summary.level]).toBe('B')
  })
  it('breaks E/F episodes at gaps and excludes the incomplete last cycle', () => {
    const stats = summarize([row(0,80,1), row(60,0,0), row(120,120,1), row(240,90,1), row(300,0,0,15)], 'speed')
    expect(stats.longest).toBe(60)
    expect(stats.assessed).toBe(180)
    expect(stats.ef).toBe(100)
    expect(stats.times[6]).toBe(75)
  })
  it('never substitutes SUMO timeLoss or legacy observed queues', () => {
    const old = row(0,80,1)
    old.metrics[delay].evidence.method = 'TCCS_F21_F22_F23_OBSERVED_NGE'
    expect(value(old, delay)).toBeUndefined()
    expect(technicalRow(old).metrics[delay].value).toBeNull()
    delete old.metrics[delay]
    expect(summarize([old], 'speed').level).toBe(6)
    expect(ranking([old], 'speed', true)[0].ef).toBeUndefined()
  })
  it('keeps a qualified subset separate from the full approach', () => {
    const partial = row(0,0,0)
    const lane = row(0,101,1).metrics[delay]
    partial.metrics[delay].evidence.qualified_lanes = { ...lane.evidence, value: 101, status: 'AVAILABLE' }
    expect(ranking([partial], 'speed')[0].level).toBe(6)
    expect(ranking([partial], 'speed', true)[0].level).toBe(5)
    expect(value(partial, delay)).toBeUndefined()
  })
})
