import { useEffect, useRef, type ReactNode } from 'react'
import { finiteNumber } from '@/utils/intersectionDetail'

export function DetailSection({ title, description, action, children, className = '' }: {
  title: string; description?: string; action?: ReactNode; children: ReactNode; className?: string
}) {
  return <section className={`id-panel ${className}`} aria-label={title}>
    <div className="id-section-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>
    {children}
  </section>
}

export function DetailValue({ value, unit, decimals = 0 }: { value: number | null | undefined; unit?: string; decimals?: number }) {
  return finiteNumber(value)
    ? <span className="id-number">{value.toLocaleString('vi-VN', { maximumFractionDigits: decimals })}{unit && <small> {unit}</small>}</span>
    : <span className="id-unavailable" aria-label="Chưa có dữ liệu">—</span>
}

export function SignalState({ status }: { status: string | null | undefined }) {
  const normalized = status?.toUpperCase()
  // Preserve MIXED/unknown strings verbatim; never derive a color from phase names.
  const tone = normalized === 'GREEN' ? 'green' : normalized === 'YELLOW' ? 'yellow' : normalized === 'RED' ? 'red' : 'neutral'
  return <span className={`id-signal id-signal-${tone}`}><i aria-hidden="true" />{status || 'Chưa có dữ liệu'}</span>
}

export function DetailConfirmDialog({ title, children, onConfirm, onCancel }: {
  title: string; children: ReactNode; onConfirm: () => void; onCancel: () => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    ref.current?.querySelector<HTMLButtonElement>('button')?.focus()
    return () => previous?.focus()
  }, [])
  return <div className="id-dialog-backdrop" onClick={onCancel}>
    <div className="id-dialog" ref={ref} role="dialog" aria-modal="true" aria-labelledby="id-confirm-title"
      onClick={event => event.stopPropagation()}
      onKeyDown={event => {
        if (event.key === 'Escape') onCancel()
        if (event.key !== 'Tab') return
        const buttons = ref.current?.querySelectorAll<HTMLButtonElement>('button')
        if (!buttons?.length) return
        const first = buttons[0], last = buttons[buttons.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }}>
      <h2 id="id-confirm-title">{title}</h2><div className="id-dialog-copy">{children}</div>
      <div className="id-actions"><button className="id-button" onClick={onCancel}>Hủy</button>
        <button className="id-button id-button-primary" onClick={onConfirm}>Xác nhận và áp dụng</button></div>
    </div>
  </div>
}
