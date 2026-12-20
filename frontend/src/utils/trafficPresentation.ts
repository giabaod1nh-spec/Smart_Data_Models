import locations from '@/data/trafficLocations.json'

// Presentation metadata only. Never feed this catalog back into SUMO, Orion or API IDs.
export const TRAFFIC_LOCATIONS = locations
export type IntersectionKey = 'A' | 'B' | 'C' | 'D' | 'M'

export function intersectionKey(id: string | null | undefined): string {
  const value = (id ?? '').trim()
  return value.replace(/^urn:ngsi-ld:Intersection:/, '').replace(/^(?:OSM )?Intersection\s+/i, '').replace(/^Giao lộ\s+/i, '')
}

export function intersectionName(id: string | null | undefined, sourceName?: string | null): string {
  const key = intersectionKey(id)
  const known = locations.intersections.find(item => item.id === key)
  if (known) return known.name
  if (sourceName?.trim()) return sourceName.trim()
  return key ? `Giao lộ ${key}` : 'Chưa xác định giao lộ'
}

export function numberVi(value: number | null | undefined, decimals = 0): string {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('vi-VN', { maximumFractionDigits: decimals }) : '—'
}
