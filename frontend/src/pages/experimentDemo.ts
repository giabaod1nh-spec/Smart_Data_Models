import type { ResearchComparison, ResearchMetric, ResearchRun } from '@/types/research'

function sample(value: number, unit: string): ResearchMetric {
  return { value, unit, status: 'AVAILABLE', population: 'DEMO', numerator: null, denominator: null, reasons: [], evidence: {} }
}

function delta(metric: string, unit: string, fixed: number, adaptive: number): ResearchComparison['metrics'][number] {
  const higherIsBetter = metric === 'throughput_veh_per_hour' || metric === 'completion_ratio_pct'
  const improvementPct = (higherIsBetter ? adaptive - fixed : fixed - adaptive) / fixed * 100
  return { metric, unit, fixed: sample(fixed, unit), adaptive: sample(adaptive, unit), improvementPct, reason: '' }
}

type Values = [waiting: number, queue: number, travel: number, throughput: number, completionPct: number]

function demoPair(condition: string, requested: number, fixed: Values, adaptive: Values): ResearchComparison {
  function run(mode: 'FIXED' | 'ADAPTIVE'): ResearchRun {
    return {
      publication: { runId: `${condition}-${mode}`, status: 'DEMO', revision: 0, resultId: null, reason: '' },
      metadata: { manifest: { control_mode: mode, sumo_seed: 42, measurement: { traffic_condition: condition } } },
    }
  }

  function cohort(pct: number) {
    const completed = requested * pct / 100
    return { requested_vehicles: requested, completed_trips: completed, unfinished_trips: requested - completed }
  }

  return {
    compatible: true, reasons: [], warnings: [],
    fixed: run('FIXED'), adaptive: run('ADAPTIVE'),
    fixedCohort: cohort(fixed[4]), adaptiveCohort: cohort(adaptive[4]),
    metrics: [
      delta('average_waiting_time_sec', 's/completed vehicle', fixed[0], adaptive[0]),
      delta('average_queue_spatial_length_m', 'm/monitored lane', fixed[1], adaptive[1]),
      delta('average_travel_time_sec', 's/completed vehicle', fixed[2], adaptive[2]),
      delta('throughput_veh_per_hour', 'veh/h', fixed[3], adaptive[3]),
      delta('completion_ratio_pct', '%', fixed[4], adaptive[4]),
    ],
  }
}

// Synthetic cohorts keep the displayed trip counts consistent with the illustrative percentages.
export const demoPairs = [
  demoPair('NORMAL', 400, [23, 0.85, 102, 4260, 60], [21.8, 0.79, 99.5, 4320, 61]),
  demoPair('MORNING_PEAK', 1000, [68.5, 12.8, 168.4, 7200, 48], [56.2, 10.2, 151.6, 7800, 53]),
  demoPair('EVENING_PEAK', 1000, [78.6, 16.5, 182.5, 7440, 45], [63.4, 12.8, 163.2, 8160, 50]),
  demoPair('RAIN', 400, [38.6, 3.8, 135.2, 3900, 55], [34.5, 3.3, 128.7, 4032, 57]),
  demoPair('ACCIDENT', 400, [62.4, 10.6, 165.3, 3360, 46], [54.8, 8.9, 154.6, 3552, 49]),
  demoPair('CONSTRUCTION', 400, [49.8, 7.5, 148.6, 3600, 50], [44.2, 6.4, 140.8, 3768, 53]),
]
