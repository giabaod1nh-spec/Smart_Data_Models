/**
 * useLiveVehicleStream — WebSocket client for Control API /ws/live.
 *
 * Keeps the latest frame in a ref for the canvas rAF loop; only bumps React
 * state for connection status + lightweight statistics HUD.
 */
import { useCurrentRun } from './useCurrentRun'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { MutableRefObject } from 'react'
import type {
  LiveFrame,
  LiveNetworkGeometry,
  LiveStatistics,
  LiveWsStatus,
} from '@/types/liveTraffic'
import { enrichNetworkGeometry, getBundledNetwork } from '@/utils/liveNetworkGeometry'

const DEFAULT_PATH = '/live/ws'
const FALLBACK_PATHS = ['/live/ws', '/ws/live']
const MAX_BACKOFF_MS = 15_000
const BASE_BACKOFF_MS = 500

function resolveWsUrl(path: string): string {
  const configured = (import.meta.env.VITE_LIVE_WS_URL as string | undefined)?.trim()
  if (configured) return configured

  const wsPath =
    (import.meta.env.VITE_LIVE_WS_PATH as string | undefined)?.trim() || path || DEFAULT_PATH
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}${wsPath.startsWith('/') ? wsPath : `/${wsPath}`}`
}

function candidateWsUrls(): string[] {
  const configured = (import.meta.env.VITE_LIVE_WS_URL as string | undefined)?.trim()
  if (configured) return [configured]

  const preferred =
    (import.meta.env.VITE_LIVE_WS_PATH as string | undefined)?.trim() || DEFAULT_PATH
  const paths = [preferred, ...FALLBACK_PATHS.filter((p) => p !== preferred)]
  const urls = paths.map((p) => resolveWsUrl(p))
  // Dev fallback: Control API direct (when Vite proxy WS is misconfigured / not restarted)
  if (import.meta.env.DEV) {
    urls.push('ws://127.0.0.1:9090/live/ws', 'ws://127.0.0.1:9090/ws/live')
  }
  return [...new Set(urls)]
}

export interface UseLiveVehicleStreamResult {
  status: LiveWsStatus
  /** Latest frame (also mirrored in frameRef for canvas). */
  frame: LiveFrame | null
  frameRef: MutableRefObject<LiveFrame | null>
  subscribeFrames?: (receive: (frame: LiveFrame) => void) => () => void
  network: LiveNetworkGeometry | null
  stats: LiveStatistics | null
  simulationTime: number | null
}

export function useLiveVehicleStream(enabled = true): UseLiveVehicleStreamResult {
  const current = useCurrentRun()
  const activeRunRef = useRef<string | null>(null)
  const runId = current.data?.simulationRunId ?? null
  const generation = current.data?.runGeneration
  const [scope, setScope] = useState({ runId, generation, enabled })
  const [status, setStatus] = useState<LiveWsStatus>('disconnected')
  const [frame, setFrame] = useState<LiveFrame | null>(null)
  const [network, setNetwork] = useState<LiveNetworkGeometry | null>(() => getBundledNetwork())
  const [stats, setStats] = useState<LiveStatistics | null>(null)
  const [simulationTime, setSimulationTime] = useState<number | null>(null)

  const frameRef = useRef<LiveFrame | null>(null)
  const listeners = useRef(new Set<(frame: LiveFrame) => void>())
  const subscribeFrames = useCallback((receive: (frame: LiveFrame) => void) => {
    listeners.current.add(receive)
    return () => { listeners.current.delete(receive) }
  }, [])
  const wsRef = useRef<WebSocket | null>(null)
  const attemptRef = useRef(0)
  const urlIndexRef = useRef(0)
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // Throttle React state updates so hundreds of vehicles do not re-render the page at 10Hz
  const lastHudAt = useRef(0)

  // Invalidate the HUD and the map together, even on a new generation with the same ID.
  if (scope.runId !== runId || scope.generation !== generation || scope.enabled !== enabled) {
    setScope({ runId, generation, enabled })
    setFrame(null); setStats(null); setSimulationTime(null)
    if (!enabled) setStatus('disconnected')
  }
  useLayoutEffect(() => {
    activeRunRef.current = runId
    frameRef.current = null
    lastHudAt.current = 0
  }, [runId, generation, enabled])

  useEffect(() => {
    if (!enabled) return

    let disposed = false
    urlIndexRef.current = 0
    const urls = candidateWsUrls()

    const clearReconnect = () => {
      if (reconnectTimer.current) {
        clearTimeout(reconnectTimer.current)
        reconnectTimer.current = null
      }
    }

    const connect = () => {
      if (disposed) return
      clearReconnect()
      const url = urls[urlIndexRef.current % urls.length]
      setStatus((prev) => (prev === 'connected' ? prev : 'connecting'))

      let ws: WebSocket
      try {
        ws = new WebSocket(url)
      } catch {
        setStatus('error')
        scheduleReconnect()
        return
      }

      wsRef.current = ws

      ws.onopen = () => {
        if (disposed || wsRef.current !== ws) return
        attemptRef.current = 0
        setStatus('connected')
      }

      ws.onmessage = (ev) => {
        if (disposed || wsRef.current !== ws) return
        try {
          const msg = JSON.parse(String(ev.data)) as {
            type?: string
            simulationRunId?: string
            network?: LiveNetworkGeometry
            seq?: number
            simulationTime?: number
            vehicles?: LiveFrame['vehicles']
            trafficLights?: LiveFrame['trafficLights']
            statistics?: LiveStatistics
          }
          if (msg.type === 'network' && msg.network) {
            setNetwork(enrichNetworkGeometry(msg.network))
            return
          }
          if (msg.type === 'frame' || Array.isArray(msg.vehicles)) {
            if (!msg.statistics || !msg.simulationRunId || (activeRunRef.current && msg.simulationRunId !== activeRunRef.current)) return
            if (frameRef.current?.simulationRunId !== msg.simulationRunId) { lastHudAt.current = 0; setFrame(null); setStats(null) }
            const next: LiveFrame = {
              type: 'frame',
              simulationRunId: msg.simulationRunId,
              seq: Number(msg.seq ?? 0),
              simulationTime: Number(msg.simulationTime ?? 0),
              vehicles: msg.vehicles ?? [],
              trafficLights: msg.trafficLights ?? [],
              statistics: msg.statistics ?? {
                vehicleCount: 0,
                averageSpeed: 0,
                waitingVehicles: 0,
              },
            }
            const previous = frameRef.current
            if (previous && previous.simulationRunId === next.simulationRunId && next.seq <= previous.seq) return
            frameRef.current = next
            listeners.current.forEach(receive => receive(next))
            const now = performance.now()
            // HUD / React state at ~4 Hz; canvas reads frameRef every rAF
            if (!previous || previous.simulationRunId !== next.simulationRunId || now - lastHudAt.current >= 250) {
              lastHudAt.current = now
              setFrame(next)
              setStats(next.statistics)
              setSimulationTime(next.simulationTime)
            }
          }
        } catch {
          // ignore malformed payloads
        }
      }

      ws.onerror = () => {
        if (disposed || wsRef.current !== ws) return
        setStatus('error')
      }

      ws.onclose = () => {
        if (disposed || wsRef.current !== ws) return
        frameRef.current = null; setFrame(null); setStats(null); setSimulationTime(null)
        wsRef.current = null
        // Rotate URL candidates when proxy path fails
        urlIndexRef.current = (urlIndexRef.current + 1) % urls.length
        setStatus('disconnected')
        scheduleReconnect()
      }
    }

    const scheduleReconnect = () => {
      if (disposed) return
      const attempt = attemptRef.current++
      const jitter = Math.random() * 300
      const delay = Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * 2 ** Math.min(attempt, 5) + jitter)
      reconnectTimer.current = setTimeout(connect, delay)
    }

    // StrictMode's discarded effect is cleaned up before this timer creates a
    // socket; it no longer closes a handshake that has only just started.
    reconnectTimer.current = setTimeout(connect, 0)

    return () => {
      disposed = true
      clearReconnect()
      const socket = wsRef.current
      wsRef.current = null
      try {
        if (socket) {
          socket.onmessage = null
          socket.onerror = null
          socket.onclose = null
          if (socket.readyState === WebSocket.CONNECTING) {
            socket.onopen = () => { socket.onopen = null; socket.close() }
          } else {
            socket.onopen = null
            socket.close()
          }
        }
      } catch {
        /* ignore */
      }
    }
  }, [enabled])

  // HTTP fallback for geometry (same-origin proxy, then direct Control API in dev)
  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    let resolved = false
    let fetching = false
    const controller = new AbortController()
    const paths = [
      (import.meta.env.VITE_LIVE_NETWORK_PATH as string | undefined)?.trim() || '/live/network',
    ]
    if (import.meta.env.DEV) {
      paths.push('http://127.0.0.1:9090/live/network')
    }

    const tryFetch = async () => {
      if (cancelled || resolved || fetching) return
      fetching = true
      try {
        for (const path of paths) {
          if (cancelled) return
          try {
            const r = await fetch(path, { signal: controller.signal })
            if (!r.ok) continue
            const raw = (await r.json()) as LiveNetworkGeometry & { network?: LiveNetworkGeometry }
            const geom = enrichNetworkGeometry(raw.network ?? raw)
            if (!cancelled && geom?.bounds && Array.isArray(geom.edges) && geom.edges.length > 0) {
              setNetwork(geom)
              resolved = true
              return
            }
          } catch {
            /* try next */
          }
        }
      } finally {
        fetching = false
      }
    }

    void tryFetch()
    const retry = window.setInterval(() => {
      if (!cancelled) void tryFetch()
    }, 8000)

    return () => {
      cancelled = true
      controller.abort()
      window.clearInterval(retry)
    }
  }, [enabled])

  const sameRun = !current.data || frame?.simulationRunId === current.data.simulationRunId
  return { status, frame: sameRun ? frame : null, frameRef, network, subscribeFrames,
    stats: sameRun ? stats : null, simulationTime: sameRun ? simulationTime : null }
}
