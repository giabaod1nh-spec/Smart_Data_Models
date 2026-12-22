import { useEffect, useRef, useState } from 'react'
import { useCommandStatus } from './useControlCommand'
import type { ControlProxyQueuedResponse } from '@/types/control'
import { operationsError } from '@/utils/operationsLabels'

interface ExpectedObservation { field: string; value: string | number; after: number }
interface CommandFeedback { label: string; phase: 'accepted' | 'applied' | 'failed'; message: string; commandId: string | null; expected?: ExpectedObservation }
export type CommandObservations = Record<string, { value: string | number | null | undefined; updatedAt: number }>

/** Keep queue acceptance separate from actual engine execution. */
export function useDetailCommand(onAccepted: () => void, observations: CommandObservations = {}) {
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState<CommandFeedback | null>(null)
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const status = useCommandStatus(feedback?.commandId ?? null)
  const canonical = status.data
  const expected = feedback?.expected
  const observed = expected ? observations[expected.field] : undefined
  const confirmed = Boolean(expected && observed && observed.updatedAt > expected.after && observed.value === expected.value)
  const phase = canonical?.lifecycleStatus === 'FAILED' || canonical?.lifecycleStatus === 'EXPIRED'
    || canonical?.lifecycleStatus === 'UNKNOWN_OUTCOME' ? 'failed'
    : canonical?.executionStatus === 'APPLIED_AT_SUMO' || confirmed ? 'applied' : feedback?.phase
  const message = canonical?.error?.message ?? (phase === 'applied' ? 'Bộ điều khiển đã áp dụng lệnh. Đang chờ số liệu tiếp theo.' : feedback?.message)

  async function execute(label: string, action: () => Promise<ControlProxyQueuedResponse>, expectation?: { field: string; value: string | number }) {
    const startedAt = Date.now()
    setPending(true)
    setFeedback(null)
    try {
      const response = await action()
      if (!mounted.current) return
      const body = response.data as { commandId?: string } | undefined
      setFeedback({ label, phase: response.applied === true ? 'applied' : 'accepted',
        message: 'Đã tiếp nhận lệnh. Đang chờ xác nhận thực thi.', commandId: body?.commandId ?? null,
        expected: expectation ? { ...expectation, after: startedAt } : undefined })
      onAccepted()
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string | { message?: string } } } })?.response?.data?.detail
      const detailMessage = typeof detail === 'string' ? detail : detail?.message
      if (mounted.current) setFeedback({ label, phase: 'failed', message: operationsError(error, 'Không thực hiện được lệnh.', detailMessage), commandId: null })
    } finally {
      if (mounted.current) setPending(false)
    }
  }
  return { execute, pending, feedback: feedback ? { ...feedback, phase, message } : null }
}
