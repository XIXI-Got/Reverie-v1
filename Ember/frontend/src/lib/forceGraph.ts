import type { NetworkEdge, NetworkNode } from './api'

export function readCssVar(name: string, fallback = ''): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

export const NODE_COLORS: Record<string, string> = {
  // Card categories (cognitive graph)
  '个人记忆': '#E88868',
  '工作记忆': '#FFBE78',
  '技术记忆': '#5EC4D4',
  '未分类': '#9A9288',
  // legacy aliases
  '技术知识': '#5EC4D4',
  '观点讨论': '#FFBE78',
  card: '#FFBE78',
  // legacy bucket types (only if still returned)
  dynamic: '#FFBE78',
  permanent: '#E88868',
  feel: '#FFEAB8',
  archived: '#4A443C',
  chain: '#5EC4D4',
}

/** Legends that map to backend edge kinds / card categories. */
export const NETWORK_NODE_LEGEND = ['个人记忆', '工作记忆', '技术记忆', '未分类'] as const
export const NETWORK_EDGE_LEGEND = [
  { kind: 'similarity', labelKey: 'network.edgeSimilarity' },
  { kind: 'chain_next', labelKey: 'network.edgeChainNext' },
  { kind: 'source_shared', labelKey: 'network.edgeSourceShared' },
  { kind: 'both', labelKey: 'network.edgeBoth' },
] as const

const NODE_COLOR_VARS: Record<string, string> = {
  '个人记忆': '--network-node-personal',
  '工作记忆': '--network-node-work',
  '技术记忆': '--network-node-tech',
  '未分类': '--network-node-uncategorized',
  card: '--network-node-dynamic',
  dynamic: '--network-node-dynamic',
  permanent: '--network-node-permanent',
  feel: '--network-node-feel',
  archived: '--network-node-archived',
  chain: '--network-node-chain',
}

export function getNetworkNodeColor(typeOrCategory: string): string {
  const key = typeOrCategory || 'card'
  const cssVar = NODE_COLOR_VARS[key]
  if (cssVar) {
    const fromCss = readCssVar(cssVar)
    if (fromCss) return fromCss
  }
  return NODE_COLORS[key] || NODE_COLORS.card
}

export function networkNodeVisualKey(n: NetworkNode): string {
  const cat = (n.category || '').trim()
  if (cat) {
    if (cat === '技术知识') return '技术记忆'
    if (cat === '观点讨论') return '工作记忆'
    return cat
  }
  return n.type || 'card'
}

export function hexToRgba(hex: string, alpha: number): string {
  const h = hex.replace('#', '')
  const r = parseInt(h.slice(0, 2), 16)
  const g = parseInt(h.slice(2, 4), 16)
  const b = parseInt(h.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

export function networkNodeRadius(n: NetworkNode): number {
  return Math.max(4, Math.min(11, (n.score || 0) * 0.65))
}

function networkNodePhase(id: string): number {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0
  return (h % 628) / 100
}

export function networkEdgeWeight(e: NetworkEdge): number {
  return e.raw_similarity ?? e.similarity ?? 0.5
}

export type NetworkTuning = {
  repulse: number
  springBase: number
  springSimScale: number
  damping: number
  restBase: number
  restSimScale: number
  dragFollowBase: number
  dragFollowSimScale: number
  floatAmp: number
  floatSpeed: number
  centerSpread: number
  clusterOffsetX: number
  clusterOffsetY: number
  wingSpreadX: number
  wingSpreadY: number
  isolatedDegreeMax: number
  relationLineMul: number
  bothLineMul: number
  glowFocusStrength: number
  glowFocusSize: number
  glowNeighborStrength: number
  glowNeighborSize: number
  glowEdgeHalo: number
  glowEdgeHaloWidth: number
  glowEdgeBoost: number
  glowDimEdge: number
  glowDimNode: number
}

export function networkLayoutTuning(tuning: NetworkTuning, uniformRing: boolean): NetworkTuning {
  if (!uniformRing) return tuning
  const spread = (tuning.wingSpreadX + tuning.wingSpreadY) / 2
  return { ...tuning, wingSpreadX: spread, wingSpreadY: spread }
}

export const NETWORK_TUNING_DEFAULTS: NetworkTuning = {
  repulse: 3400,
  springBase: 1,
  springSimScale: 1,
  damping: 8,
  restBase: 360,
  restSimScale: 10,
  dragFollowBase: 0.01,
  dragFollowSimScale: 0.01,
  floatAmp: 0,
  floatSpeed: 0,
  centerSpread: 0.62,
  clusterOffsetX: 0,
  clusterOffsetY: 0.35,
  wingSpreadX: 0.72,
  wingSpreadY: 0.42,
  isolatedDegreeMax: 2,
  relationLineMul: 0.6,
  bothLineMul: 0.7,
  glowFocusStrength: 0.28,
  glowFocusSize: 4.5,
  glowNeighborStrength: 0.26,
  glowNeighborSize: 3.2,
  glowEdgeHalo: 0.04,
  glowEdgeHaloWidth: 2.8,
  glowEdgeBoost: 1,
  glowDimEdge: 0.65,
  glowDimNode: 0.43,
}

function networkEdgeRestLength(e: NetworkEdge, tuning: NetworkTuning): number {
  const sim = networkEdgeWeight(e)
  const kind = e.kind || 'similarity'
  const base = tuning.restBase - sim * tuning.restSimScale
  if (kind === 'relation') return base * 0.92
  if (kind === 'both') return base * 0.85
  return base
}

export function networkDrawPos(
  base: { x: number; y: number },
  id: string,
  tSec: number,
  tuning: NetworkTuning,
): { x: number; y: number } {
  const phase = networkNodePhase(id)
  const drift = tuning.floatAmp * (0.75 + (phase % 1) * 0.35)
  const spd = tuning.floatSpeed
  return {
    x: base.x + Math.sin(tSec * spd + phase * 1.4) * drift,
    y: base.y + Math.sin(tSec * spd * 0.78 + phase * 0.9) * (drift * 0.65),
  }
}

function networkFindMainCluster(nodes: NetworkNode[], edges: NetworkEdge[]): Set<string> {
  const adj = new Map<string, Set<string>>()
  for (const n of nodes) adj.set(n.id, new Set())
  for (const e of edges) {
    adj.get(e.source)?.add(e.target)
    adj.get(e.target)?.add(e.source)
  }
  const visited = new Set<string>()
  let best: string[] = []
  for (const n of nodes) {
    if (visited.has(n.id)) continue
    const comp: string[] = []
    const q = [n.id]
    visited.add(n.id)
    while (q.length) {
      const cur = q.pop()!
      comp.push(cur)
      for (const nb of adj.get(cur) || []) {
        if (!visited.has(nb)) {
          visited.add(nb)
          q.push(nb)
        }
      }
    }
    if (comp.length > best.length) best = comp
  }
  return new Set(best)
}

export function networkComputeInitialLayout(
  nodes: NetworkNode[],
  edges: NetworkEdge[],
  layout: Record<string, { x: number; y: number }>,
  W: number,
  H: number,
  tuning: NetworkTuning,
): Record<string, { x: number; y: number }> {
  const cx = W / 2
  const cy = H / 2
  const base = Math.min(W, H)
  const centerR = base * tuning.centerSpread
  const clusterCx = cx + tuning.clusterOffsetX * base
  const clusterCy = cy + tuning.clusterOffsetY * base
  const ringRx = base * tuning.wingSpreadX
  const ringRy = base * tuning.wingSpreadY
  const positions: Record<string, { x: number; y: number }> = {}

  const degree: Record<string, number> = {}
  for (const n of nodes) degree[n.id] = 0
  for (const e of edges) {
    degree[e.source] = (degree[e.source] || 0) + 1
    degree[e.target] = (degree[e.target] || 0) + 1
  }

  const mainCluster = networkFindMainCluster(nodes, edges)
  const core: NetworkNode[] = []
  let wings: NetworkNode[] = []
  for (const n of nodes) {
    const inMain = mainCluster.has(n.id)
    const deg = degree[n.id] || 0
    if (inMain && deg > tuning.isolatedDegreeMax) core.push(n)
    else wings.push(n)
  }
  if (!core.length) {
    for (const n of nodes) {
      if (mainCluster.has(n.id)) core.push(n)
    }
    wings = nodes.filter(n => !core.some(c => c.id === n.id))
  }

  core.forEach(n => {
    const hint = layout[n.id]
    if (hint) {
      positions[n.id] = { x: clusterCx + hint.x * centerR, y: clusterCy + hint.y * centerR }
    } else {
      positions[n.id] = {
        x: clusterCx + (Math.random() - 0.5) * centerR * 0.4,
        y: clusterCy + (Math.random() - 0.5) * centerR * 0.4,
      }
    }
  })

  const left: NetworkNode[] = []
  const right: NetworkNode[] = []
  wings.forEach((n, i) => (i % 2 === 0 ? left : right).push(n))

  const placeWingArc = (list: NetworkNode[], startAngle: number, endAngle: number) => {
    const n = list.length
    list.forEach((node, i) => {
      const t = n > 1 ? i / (n - 1) : 0.5
      const phase = networkNodePhase(node.id)
      const angle = startAngle + (endAngle - startAngle) * t + (phase % 1 - 0.5) * 0.14
      const radial = 1 + (phase % 1 - 0.5) * 0.1
      positions[node.id] = {
        x: cx + Math.cos(angle) * ringRx * radial,
        y: cy + Math.sin(angle) * ringRy * radial,
      }
    })
  }
  placeWingArc(left, Math.PI * 0.52, Math.PI * 1.48)
  placeWingArc(right, -Math.PI * 0.48, Math.PI * 0.48)

  return positions
}

export function networkEdgeKey(e: NetworkEdge): string {
  return e.source < e.target ? `${e.source}|${e.target}` : `${e.target}|${e.source}`
}

export function networkGetFocusSets(focusId: string | null, edges: NetworkEdge[]) {
  const neighbors = new Set<string>()
  const linkedEdges = new Set<string>()
  if (!focusId) return { neighbors, linkedEdges }
  for (const e of edges) {
    if (e.source === focusId) {
      neighbors.add(e.target)
      linkedEdges.add(networkEdgeKey(e))
    } else if (e.target === focusId) {
      neighbors.add(e.source)
      linkedEdges.add(networkEdgeKey(e))
    }
  }
  return { neighbors, linkedEdges }
}

export function networkNodeGlow(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  r: number,
  color: string,
  strength: number,
  spread: number,
) {
  const glowR = r * spread
  const glow = ctx.createRadialGradient(x, y, r * 0.55, x, y, glowR)
  glow.addColorStop(0, hexToRgba(color, strength))
  glow.addColorStop(0.55, hexToRgba(color, strength * 0.32))
  glow.addColorStop(1, hexToRgba(color, 0))
  ctx.beginPath()
  ctx.arc(x, y, glowR, 0, Math.PI * 2)
  ctx.fillStyle = glow
  ctx.fill()
}

export function networkHitTest(
  x: number,
  y: number,
  data: { nodes: NetworkNode[]; positions: Record<string, { x: number; y: number }> },
  tSec: number,
  tuning: NetworkTuning,
): string | null {
  for (const n of data.nodes) {
    const base = data.positions[n.id]
    if (!base) continue
    const p = networkDrawPos(base, n.id, tSec, tuning)
    const r = networkNodeRadius(n)
    const dx = x - p.x
    const dy = y - p.y
    if (dx * dx + dy * dy <= (r + 8) * (r + 8)) return n.id
  }
  return null
}

export type NetworkView = { panX: number; panY: number; scale: number }

export function networkScreenToWorld(sx: number, sy: number, view: NetworkView) {
  return {
    x: (sx - view.panX) / view.scale,
    y: (sy - view.panY) / view.scale,
  }
}

export function networkCollectDragNeighbors(
  nodeId: string,
  edges: NetworkEdge[],
  positions: Record<string, { x: number; y: number }>,
  tuning: NetworkTuning,
) {
  const connectedStarts: Record<string, { x: number; y: number }> = {}
  const pullById: Record<string, number> = {}
  for (const e of edges) {
    let neighborId: string | null = null
    if (e.source === nodeId) neighborId = e.target
    else if (e.target === nodeId) neighborId = e.source
    if (!neighborId || !positions[neighborId]) continue
    connectedStarts[neighborId] = { x: positions[neighborId].x, y: positions[neighborId].y }
    const kind = e.kind || 'similarity'
    const kindMul = kind === 'both' ? 1.2 : kind === 'relation' ? 1.1 : 1
    const pull = (tuning.dragFollowBase + networkEdgeWeight(e) * tuning.dragFollowSimScale) * kindMul
    pullById[neighborId] = Math.max(pullById[neighborId] ?? 0, pull)
  }
  return { connectedStarts, pullById }
}

function networkCanvasScale(canvas: HTMLCanvasElement) {
  const rect = canvas.getBoundingClientRect()
  const w = canvas.offsetWidth || rect.width
  const h = canvas.offsetHeight || rect.height
  if (rect.width <= 0 || rect.height <= 0) return { sx: 1, sy: 1 }
  return { sx: w / rect.width, sy: h / rect.height }
}

export function networkCanvasPoint(canvas: HTMLCanvasElement, clientX: number, clientY: number) {
  const rect = canvas.getBoundingClientRect()
  const { sx, sy } = networkCanvasScale(canvas)
  return {
    x: (clientX - rect.left) * sx,
    y: (clientY - rect.top) * sy,
  }
}

export function networkPinchDistance(
  a: { x: number; y: number },
  b: { x: number; y: number },
): number {
  const dx = a.x - b.x
  const dy = a.y - b.y
  return Math.sqrt(dx * dx + dy * dy)
}

export function networkPinchMidpoint(
  a: { x: number; y: number },
  b: { x: number; y: number },
): { x: number; y: number } {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
}

export type NetworkVel = { vx: number; vy: number }

export const NETWORK_MIN_SPEED = 0.04

export function networkEnsureVel(velocities: Record<string, NetworkVel>, id: string): NetworkVel {
  if (!velocities[id]) velocities[id] = { vx: 0, vy: 0 }
  return velocities[id]
}

export function networkFilterEdges(edges: NetworkEdge[], topN = 4): NetworkEdge[] {
  const kept = new Set<string>()
  const out: NetworkEdge[] = []

  for (const e of edges) {
    const kind = e.kind || 'similarity'
    // Same-chain clique edges are intentionally dropped (too dense).
    if (kind === 'segment') continue
    const w = networkEdgeWeight(e)
    const structural = kind === 'relation' || kind === 'both'
      || kind === 'chain_next' || kind === 'source_shared' || kind === 'sequence'
    if (structural && w >= 0.4) {
      const key = networkEdgeKey(e)
      if (!kept.has(key)) {
        kept.add(key)
        out.push(e)
      }
    }
  }

  const byNode = new Map<string, NetworkEdge[]>()
  for (const e of edges) {
    for (const id of [e.source, e.target]) {
      if (!byNode.has(id)) byNode.set(id, [])
      byNode.get(id)!.push(e)
    }
  }
  for (const list of byNode.values()) {
    const sorted = [...list].sort((a, b) => networkEdgeWeight(b) - networkEdgeWeight(a))
    for (const e of sorted.slice(0, topN)) {
      const key = networkEdgeKey(e)
      if (!kept.has(key)) {
        kept.add(key)
        out.push(e)
      }
    }
  }
  return out
}

export function networkClusterKey(node: NetworkNode): string {
  if (node.id.startsWith('chain:')) {
    const parts = node.id.split(':')
    return parts.length >= 2 ? `chain-${parts[1]}` : 'chain'
  }
  return networkNodeVisualKey(node)
}

export function networkApplyClusterOffsets(
  nodes: NetworkNode[],
  positions: Record<string, { x: number; y: number }>,
  spacing = 440,
): void {
  const clusters = new Map<string, NetworkNode[]>()
  for (const n of nodes) {
    const k = networkClusterKey(n)
    if (!clusters.has(k)) clusters.set(k, [])
    clusters.get(k)!.push(n)
  }
  const keys = [...clusters.keys()].sort()
  const cols = Math.max(1, Math.ceil(Math.sqrt(keys.length)))
  const rows = Math.ceil(keys.length / cols)
  keys.forEach((k, i) => {
    const col = i % cols
    const row = Math.floor(i / cols)
    const ox = (col - (cols - 1) / 2) * spacing
    const oy = (row - (rows - 1) / 2) * spacing
    for (const n of clusters.get(k)!) {
      const p = positions[n.id]
      if (p) {
        p.x += ox
        p.y += oy
      }
    }
  })
}

export function networkHasMotion(velocities: Record<string, NetworkVel>): boolean {
  return Object.values(velocities).some(
    v => Math.abs(v.vx) > NETWORK_MIN_SPEED || Math.abs(v.vy) > NETWORK_MIN_SPEED,
  )
}

/** Push overlapping nodes apart after layout settle (static graphs). */
export function networkRelaxOverlaps(
  nodes: NetworkNode[],
  positions: Record<string, { x: number; y: number }>,
  minGap = 80,
  iterations = 120,
): void {
  for (let iter = 0; iter < iterations; iter++) {
    let moved = false
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = positions[nodes[i].id]
        const b = positions[nodes[j].id]
        if (!a || !b) continue
        const ra = networkNodeRadius(nodes[i]) + 10
        const rb = networkNodeRadius(nodes[j]) + 10
        const minDist = ra + rb + minGap
        const dx = b.x - a.x
        const dy = b.y - a.y
        const dist = Math.sqrt(dx * dx + dy * dy) || 0.001
        if (dist < minDist) {
          const push = (minDist - dist) / 2
          const fx = (dx / dist) * push
          const fy = (dy / dist) * push
          a.x -= fx
          a.y -= fy
          b.x += fx
          b.y += fy
          moved = true
        }
      }
    }
    if (!moved) break
  }
}

export function networkStepPhysics(
  data: { nodes: NetworkNode[]; edges: NetworkEdge[]; positions: Record<string, { x: number; y: number }> },
  velocities: Record<string, NetworkVel>,
  dt: number,
  dragging: Set<string>,
  tuning: NetworkTuning,
) {
  const { nodes, edges, positions } = data
  const step = Math.min(0.035, Math.max(0.006, dt))
  const damp = Math.exp(-tuning.damping * step)

  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      const a = positions[nodes[i].id], b = positions[nodes[j].id]
      if (!a || !b) continue
      const dx = b.x - a.x
      const dy = b.y - a.y
      const dist = Math.max(24, Math.sqrt(dx * dx + dy * dy))
      const rep = (tuning.repulse / (dist * dist)) * step
      const fx = (dx / dist) * rep
      const fy = (dy / dist) * rep
      if (!dragging.has(nodes[i].id)) {
        const va = networkEnsureVel(velocities, nodes[i].id)
        va.vx -= fx
        va.vy -= fy
      }
      if (!dragging.has(nodes[j].id)) {
        const vb = networkEnsureVel(velocities, nodes[j].id)
        vb.vx += fx
        vb.vy += fy
      }
    }
  }

  for (const e of edges) {
    const a = positions[e.source], b = positions[e.target]
    if (!a || !b) continue
    const dx = b.x - a.x
    const dy = b.y - a.y
    const dist = Math.max(1, Math.sqrt(dx * dx + dy * dy))
    const sim = networkEdgeWeight(e)
    const kind = e.kind || 'similarity'
    const kindK = kind === 'both' ? 1.12 : kind === 'relation' ? 1.06 : 1
    const rest = networkEdgeRestLength(e, tuning)
    const spring = (dist - rest) * (tuning.springBase + sim * tuning.springSimScale) * kindK * step
    const fx = (dx / dist) * spring
    const fy = (dy / dist) * spring
    if (!dragging.has(e.source)) {
      const va = networkEnsureVel(velocities, e.source)
      va.vx += fx
      va.vy += fy
    }
    if (!dragging.has(e.target)) {
      const vb = networkEnsureVel(velocities, e.target)
      vb.vx -= fx
      vb.vy -= fy
    }
  }

  for (const n of nodes) {
    if (dragging.has(n.id)) continue
    const p = positions[n.id]
    if (!p) continue
    const v = networkEnsureVel(velocities, n.id)
    p.x += v.vx * step
    p.y += v.vy * step
    v.vx *= damp
    v.vy *= damp
    if (Math.abs(v.vx) < NETWORK_MIN_SPEED && Math.abs(v.vy) < NETWORK_MIN_SPEED) {
      v.vx = 0
      v.vy = 0
    }
  }
}
