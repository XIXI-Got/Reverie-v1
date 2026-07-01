import { useState, useEffect, useCallback, useRef } from 'react'
import { api, type BucketMeta, type NetworkNode, type NetworkEdge } from '../lib/api'
import { useT } from '../contexts/LanguageContext'
import { useIsMobile } from '../lib/useIsMobile'

function readCssVar(name: string, fallback = ''): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

const NODE_COLORS: Record<string, string> = {
  dynamic:   '#FFBE78',
  permanent: '#E88868',
  feel:      '#FFEAB8',
  archived:  '#4A443C',
  chain:     '#5EC4D4',
}

const NODE_COLOR_VARS: Record<string, string> = {
  dynamic: '--network-node-dynamic',
  permanent: '--network-node-permanent',
  feel: '--network-node-feel',
  archived: '--network-node-archived',
  chain: '--network-node-chain',
}

function getNetworkNodeColor(type: string): string {
  const cssVar = NODE_COLOR_VARS[type]
  if (cssVar) {
    const fromCss = readCssVar(cssVar)
    if (fromCss) return fromCss
  }
  return NODE_COLORS[type] || NODE_COLORS.dynamic
}

function hexToRgba(hex: string, alpha: number): string {
  const h = hex.replace('#', '')
  const r = parseInt(h.slice(0, 2), 16)
  const g = parseInt(h.slice(2, 4), 16)
  const b = parseInt(h.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

function networkNodeRadius(n: NetworkNode): number {
  return Math.max(4, Math.min(11, (n.score || 0) * 0.65))
}

function networkNodePhase(id: string): number {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0
  return (h % 628) / 100
}

function networkEdgeWeight(e: NetworkEdge): number {
  return e.raw_similarity ?? e.similarity ?? 0.5
}

type NetworkTuning = {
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

function networkLayoutTuning(tuning: NetworkTuning, uniformRing: boolean): NetworkTuning {
  if (!uniformRing) return tuning
  const spread = (tuning.wingSpreadX + tuning.wingSpreadY) / 2
  return { ...tuning, wingSpreadX: spread, wingSpreadY: spread }
}

const NETWORK_TUNING_DEFAULTS: NetworkTuning = {
  repulse: 1120,
  springBase: 1,
  springSimScale: 1,
  damping: 8,
  restBase: 280,
  restSimScale: 10,
  dragFollowBase: 0.01,
  dragFollowSimScale: 0.01,
  floatAmp: 0.5,
  floatSpeed: 0.3,
  centerSpread: 0.55,
  clusterOffsetX: 0,
  clusterOffsetY: 0.35,
  wingSpreadX: 0.65,
  wingSpreadY: 0.36,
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

function networkDrawPos(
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

function networkComputeInitialLayout(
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
  // 左右两翼沿椭圆弧分布，从两侧围住中心集群
  placeWingArc(left, Math.PI * 0.52, Math.PI * 1.48)
  placeWingArc(right, -Math.PI * 0.48, Math.PI * 0.48)

  return positions
}

function networkEdgeKey(e: NetworkEdge): string {
  return e.source < e.target ? `${e.source}|${e.target}` : `${e.target}|${e.source}`
}

function networkGetFocusSets(focusId: string | null, edges: NetworkEdge[]) {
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

function networkNodeGlow(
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

function networkHitTest(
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

type NetworkView = { panX: number; panY: number; scale: number }

function networkScreenToWorld(sx: number, sy: number, view: NetworkView) {
  return {
    x: (sx - view.panX) / view.scale,
    y: (sy - view.panY) / view.scale,
  }
}

function networkCollectDragNeighbors(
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

function networkCanvasPoint(canvas: HTMLCanvasElement, clientX: number, clientY: number) {
  const rect = canvas.getBoundingClientRect()
  const { sx, sy } = networkCanvasScale(canvas)
  return {
    x: (clientX - rect.left) * sx,
    y: (clientY - rect.top) * sy,
  }
}

function networkPinchDistance(
  a: { x: number; y: number },
  b: { x: number; y: number },
): number {
  const dx = a.x - b.x
  const dy = a.y - b.y
  return Math.sqrt(dx * dx + dy * dy)
}

function networkPinchMidpoint(
  a: { x: number; y: number },
  b: { x: number; y: number },
): { x: number; y: number } {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
}

type NetworkVel = { vx: number; vy: number }

const NETWORK_MIN_SPEED = 0.04

function networkEnsureVel(velocities: Record<string, NetworkVel>, id: string): NetworkVel {
  if (!velocities[id]) velocities[id] = { vx: 0, vy: 0 }
  return velocities[id]
}

function networkHasMotion(velocities: Record<string, NetworkVel>): boolean {
  return Object.values(velocities).some(
    v => Math.abs(v.vx) > NETWORK_MIN_SPEED || Math.abs(v.vy) > NETWORK_MIN_SPEED,
  )
}

function networkStepPhysics(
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

export function NetworkPage({
  onSelect,
  buckets,
}: {
  onSelect: (item: Partial<BucketMeta> & { id: string }) => void
  buckets: BucketMeta[]
}) {
  const { t } = useT()
  const isMobile = useIsMobile()

  function networkTypeLabel(type: string): string {
    switch (type) {
      case 'dynamic':   return t('network.typeDynamic')
      case 'permanent': return t('network.typePermanent')
      case 'feel':      return 'feel'
      case 'chain':     return t('network.typeChain')
      case 'archived':  return t('network.typeArchived')
      default:          return type
    }
  }

  const canvasRef = useRef<HTMLCanvasElement>(null)
  const dataRef   = useRef<{ nodes: NetworkNode[]; edges: NetworkEdge[]; positions: Record<string, { x: number; y: number }> } | null>(null)
  const hoveredIdRef = useRef<string | null>(null)
  const selectedIdRef = useRef<string | null>(null)
  const animStartRef = useRef(performance.now())
  const animFrameRef = useRef<number | null>(null)
  const ctxRef = useRef<CanvasRenderingContext2D | null>(null)
  const canvasSizeRef = useRef({ w: 0, h: 0, dpr: 1 })
  const viewRef = useRef<NetworkView>({ panX: 0, panY: 0, scale: 1 })
  const dragRef = useRef<{
    pointerId: number
    startX: number
    startY: number
    startPanX: number
    startPanY: number
    startNodeX: number
    startNodeY: number
    connectedStarts: Record<string, { x: number; y: number }>
    pullById: Record<string, number>
    lastX: number
    lastY: number
    lastSampleT: number
    moved: boolean
    hitId: string | null
  } | null>(null)
  const pointersRef = useRef(new Map<number, { x: number; y: number }>())
  const pinchRef = useRef<{
    startDist: number
    startScale: number
    startPanX: number
    startPanY: number
    anchorX: number
    anchorY: number
    worldX: number
    worldY: number
  } | null>(null)
  const draggingNodesRef = useRef<Set<string>>(new Set())
  const velocitiesRef = useRef<Record<string, NetworkVel>>({})
  const lastTickRef = useRef(performance.now())
  const seedRef = useRef<{ nodes: NetworkNode[]; edges: NetworkEdge[]; layout: Record<string, { x: number; y: number }> } | null>(null)
  const tuningRef = useRef<NetworkTuning>(NETWORK_TUNING_DEFAULTS)
  const [loading, setLoading] = useState(true)
  const [error,   setError]   = useState('')
  const [tooltip, setTooltip] = useState<{
    node: NetworkNode
    x: number
    y: number
  } | null>(null)

  const settleLayout = useCallback((nodes: NetworkNode[], edges: NetworkEdge[], positions: Record<string, { x: number; y: number }>, t: NetworkTuning) => {
    const emptyDrag = new Set<string>()
    const v0: Record<string, NetworkVel> = {}
    for (let iter = 0; iter < 80; iter++) {
      networkStepPhysics({ nodes, edges, positions }, v0, 0.022, emptyDrag, t)
    }
  }, [])

  const syncCanvas = useCallback((canvas: HTMLCanvasElement) => {
    const dpr = window.devicePixelRatio || 1
    const W = canvas.offsetWidth
    const H = canvas.offsetHeight
    const prev = canvasSizeRef.current
    if (!ctxRef.current || prev.w !== W || prev.h !== H || prev.dpr !== dpr) {
      canvas.width = Math.floor(W * dpr)
      canvas.height = Math.floor(H * dpr)
      canvasSizeRef.current = { w: W, h: H, dpr }
      const ctx = canvas.getContext('2d', { alpha: true })
      if (!ctx) return null
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.imageSmoothingEnabled = true
      ctxRef.current = ctx
    }
    return { ctx: ctxRef.current, W, H }
  }, [])

  const draw = useCallback((now = performance.now()) => {
    const canvas = canvasRef.current
    const data = dataRef.current
    if (!canvas || !data) return

    const synced = syncCanvas(canvas)
    if (!synced) return
    const { ctx, W, H } = synced

    const { nodes, edges, positions } = data
    const tuning = tuningRef.current
    const hoveredId = hoveredIdRef.current
    const focusId = hoveredId ?? selectedIdRef.current
    const { neighbors, linkedEdges } = networkGetFocusSets(focusId, edges)
    const tSec = (now - animStartRef.current) / 1000
    const view = viewRef.current
    const edgeRgb = readCssVar('--network-edge-rgb', '138, 93, 30')
    const relationRgb = readCssVar('--network-edge-relation-rgb', '45, 120, 165')
    const bothRgb = readCssVar('--network-edge-both-rgb', '90, 70, 140')
    const labelHover = readCssVar('--text', '#2A1F12')
    const labelMuted = readCssVar('--network-label-muted', 'rgba(42, 31, 18, 0.72)')
    ctx.clearRect(0, 0, W, H)

    ctx.save()
    ctx.translate(view.panX, view.panY)
    ctx.scale(view.scale, view.scale)

    edges.forEach(e => {
      const a = positions[e.source], b = positions[e.target]
      if (!a || !b) return
      const sim = networkEdgeWeight(e)
      const kind = e.kind || 'similarity'
      const isLinked = !!(focusId && linkedEdges.has(networkEdgeKey(e)))
      const ax = draggingNodesRef.current.has(e.source) ? a.x : networkDrawPos(a, e.source, tSec, tuning).x
      const ay = draggingNodesRef.current.has(e.source) ? a.y : networkDrawPos(a, e.source, tSec, tuning).y
      const bx = draggingNodesRef.current.has(e.target) ? b.x : networkDrawPos(b, e.target, tSec, tuning).x
      const by = draggingNodesRef.current.has(e.target) ? b.y : networkDrawPos(b, e.target, tSec, tuning).y
      const edgeDim = focusId && !isLinked ? tuning.glowDimEdge : 1
      const edgeBoost = isLinked ? tuning.glowEdgeBoost : 1
      let strokeStyle: string
      let lineWidth: number
      let dashed = false
      if (kind === 'relation') {
        strokeStyle = `rgba(${relationRgb}, ${(0.35 + sim * 0.45) * edgeDim * (isLinked ? 1.35 : 1)})`
        lineWidth = Math.max(0.45, sim * 2.4 * tuning.relationLineMul) * edgeBoost
      } else if (kind === 'both') {
        strokeStyle = `rgba(${bothRgb}, ${(0.35 + sim * 0.42) * edgeDim * (isLinked ? 1.35 : 1)})`
        lineWidth = Math.max(0.45, sim * 1.35 * tuning.bothLineMul) * edgeBoost
      } else {
        strokeStyle = `rgba(${edgeRgb}, ${sim * 0.32 * edgeDim * (isLinked ? 1.4 : 1)})`
        lineWidth = Math.max(0.5, sim * 1.8) * edgeBoost
        dashed = !isLinked
      }
      if (isLinked) {
        ctx.beginPath()
        ctx.moveTo(ax, ay)
        ctx.lineTo(bx, by)
        ctx.strokeStyle = kind === 'relation'
          ? `rgba(${relationRgb}, ${tuning.glowEdgeHalo})`
          : kind === 'both'
            ? `rgba(${bothRgb}, ${tuning.glowEdgeHalo})`
            : `rgba(${edgeRgb}, ${tuning.glowEdgeHalo})`
        ctx.lineWidth = lineWidth * tuning.glowEdgeHaloWidth
        ctx.setLineDash([])
        ctx.stroke()
      }
      ctx.beginPath()
      ctx.moveTo(ax, ay)
      ctx.lineTo(bx, by)
      ctx.strokeStyle = strokeStyle
      ctx.lineWidth = lineWidth
      ctx.setLineDash(dashed ? [3, 4] : [])
      ctx.stroke()
      ctx.setLineDash([])
    })

    nodes.forEach(n => {
      const base = positions[n.id]
      if (!base) return
      const vel = velocitiesRef.current[n.id]
      const inMotion = vel && (Math.abs(vel.vx) > NETWORK_MIN_SPEED || Math.abs(vel.vy) > NETWORK_MIN_SPEED)
      const dragging = draggingNodesRef.current.has(n.id)
      const p = dragging || inMotion ? base : networkDrawPos(base, n.id, tSec, tuning)
      const r = networkNodeRadius(n)
      const color = getNetworkNodeColor(n.type)
      const isFocus = n.id === focusId
      const isNeighbor = neighbors.has(n.id)
      const isHighlighted = isFocus || isNeighbor
      const nodeDim = focusId && !isHighlighted ? tuning.glowDimNode : 1
      const fillAlpha = isFocus ? 1 : isNeighbor ? 0.92 : (n.resolved ? 0.5 : 0.8) * nodeDim

      if (n.pinned) {
        networkNodeGlow(ctx, p.x, p.y, r, color, 0.38 * nodeDim, 2.2)
      }

      if (isFocus) {
        networkNodeGlow(ctx, p.x, p.y, r, color, tuning.glowFocusStrength, tuning.glowFocusSize)
      } else if (isNeighbor) {
        networkNodeGlow(ctx, p.x, p.y, r, color, tuning.glowNeighborStrength, tuning.glowNeighborSize)
      }

      ctx.beginPath()
      ctx.arc(p.x, p.y, isFocus ? r * 1.1 : isNeighbor ? r * 1.04 : r, 0, Math.PI * 2)
      ctx.fillStyle = hexToRgba(color, fillAlpha)
      ctx.fill()

      const label = n.name.length > 10 ? n.name.slice(0, 10) + '…' : n.name
      const labelR = isFocus ? r * 1.1 : isNeighbor ? r * 1.04 : r
      ctx.fillStyle = isHighlighted ? labelHover : labelMuted
      const fontFamily = readCssVar('--font-body', 'Cinzel, "Source Han Serif SC", "Noto Serif SC", serif')
      ctx.font = isHighlighted
        ? `14px ${fontFamily}`
        : `13px ${fontFamily}`
      ctx.textAlign = 'center'
      ctx.fillText(label, p.x, p.y + labelR + 14)
    })

    ctx.restore()
  }, [syncCanvas])

  useEffect(() => {
    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - lastTickRef.current) / 1000)
      lastTickRef.current = now
      if (dataRef.current && !dragRef.current && networkHasMotion(velocitiesRef.current)) {
        networkStepPhysics(dataRef.current, velocitiesRef.current, dt, draggingNodesRef.current, tuningRef.current)
      }
      if (dataRef.current) draw(now)
      animFrameRef.current = requestAnimationFrame(tick)
    }
    lastTickRef.current = performance.now()
    animFrameRef.current = requestAnimationFrame(tick)
    return () => {
      if (animFrameRef.current !== null) cancelAnimationFrame(animFrameRef.current)
    }
  }, [draw])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.network()
      .then(data => {
        if (cancelled) return
        const nodes = data.nodes || []
        const edges = data.edges || []
        const layout = data.layout || {}
        const canvas = canvasRef.current
        if (!canvas) return
        const W = canvas.offsetWidth || 800
        const H = canvas.offsetHeight || 600
        const layoutTuning = networkLayoutTuning(tuningRef.current, isMobile)

        seedRef.current = { nodes, edges, layout }
        const positions = networkComputeInitialLayout(nodes, edges, layout, W, H, layoutTuning)
        settleLayout(nodes, edges, positions, layoutTuning)

        dataRef.current = { nodes, edges, positions }
        velocitiesRef.current = {}
        setLoading(false)
      })
      .catch(e => {
        if (!cancelled) {
          setError(e.message || t('network.loadFailed'))
          setLoading(false)
        }
      })
    return () => { cancelled = true }
  }, [settleLayout, isMobile, t])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    const onWheel = (e: WheelEvent) => {
      if (!dataRef.current) return
      e.preventDefault()
      const { x: mx, y: my } = networkCanvasPoint(canvas, e.clientX, e.clientY)
      const view = viewRef.current
      const world = networkScreenToWorld(mx, my, view)
      const factor = e.deltaY > 0 ? 0.92 : 1.08
      const nextScale = Math.min(3, Math.max(0.35, view.scale * factor))
      view.panX = mx - world.x * nextScale
      view.panY = my - world.y * nextScale
      view.scale = nextScale
    }

    canvas.addEventListener('wheel', onWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', onWheel)
  }, [])

  useEffect(() => {
    const onResize = () => draw()
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [draw])

  function handlePointerDown(e: React.PointerEvent<HTMLCanvasElement>) {
    const data = dataRef.current
    const canvas = canvasRef.current
    if (!data || !canvas || loading) return

    const { x, y } = networkCanvasPoint(canvas, e.clientX, e.clientY)
    pointersRef.current.set(e.pointerId, { x, y })

    if (pointersRef.current.size === 2) {
      if (dragRef.current) {
        try { canvas.releasePointerCapture(dragRef.current.pointerId) } catch { /* ignore */ }
        dragRef.current = null
        draggingNodesRef.current.clear()
        canvas.classList.remove('network-canvas-grabbing')
      }
      setTooltip(null)
      const [p1, p2] = Array.from(pointersRef.current.values())
      const mid = networkPinchMidpoint(p1, p2)
      const view = viewRef.current
      const world = networkScreenToWorld(mid.x, mid.y, view)
      pinchRef.current = {
        startDist: Math.max(24, networkPinchDistance(p1, p2)),
        startScale: view.scale,
        startPanX: view.panX,
        startPanY: view.panY,
        anchorX: mid.x,
        anchorY: mid.y,
        worldX: world.x,
        worldY: world.y,
      }
      return
    }

    if (pointersRef.current.size > 2) return

    const tSec = (performance.now() - animStartRef.current) / 1000
    const world = networkScreenToWorld(x, y, viewRef.current)
    const hitId = networkHitTest(world.x, world.y, data, tSec, tuningRef.current)
    const nodeBase = hitId ? data.positions[hitId] : null
    const neighbors = hitId
      ? networkCollectDragNeighbors(hitId, data.edges, data.positions, tuningRef.current)
      : { connectedStarts: {}, pullById: {} }

    const now = performance.now()
    if (hitId) velocitiesRef.current = {}

    dragRef.current = {
      pointerId: e.pointerId,
      startX: x,
      startY: y,
      lastX: x,
      lastY: y,
      lastSampleT: now,
      startPanX: viewRef.current.panX,
      startPanY: viewRef.current.panY,
      startNodeX: nodeBase?.x ?? 0,
      startNodeY: nodeBase?.y ?? 0,
      connectedStarts: neighbors.connectedStarts,
      pullById: neighbors.pullById,
      moved: false,
      hitId,
    }
    canvas.setPointerCapture(e.pointerId)
  }

  function handlePointerMove(e: React.PointerEvent<HTMLCanvasElement>) {
    const data = dataRef.current
    const canvas = canvasRef.current
    if (!data || !canvas) return

    const { x, y } = networkCanvasPoint(canvas, e.clientX, e.clientY)
    if (pointersRef.current.has(e.pointerId)) {
      pointersRef.current.set(e.pointerId, { x, y })
    }

    if (pointersRef.current.size >= 2 && pinchRef.current) {
      if (tooltip) setTooltip(null)
      const [p1, p2] = Array.from(pointersRef.current.values()).slice(0, 2)
      const pinch = pinchRef.current
      const dist = Math.max(24, networkPinchDistance(p1, p2))
      const mid = networkPinchMidpoint(p1, p2)
      const factor = dist / pinch.startDist
      const nextScale = Math.min(3, Math.max(0.35, pinch.startScale * factor))
      const view = viewRef.current
      view.scale = nextScale
      view.panX = mid.x - pinch.worldX * nextScale
      view.panY = mid.y - pinch.worldY * nextScale
      canvas.classList.add('network-canvas-grabbing')
      return
    }

    const drag = dragRef.current

    if (drag && drag.pointerId === e.pointerId) {
      if (tooltip) setTooltip(null)
      const dx = x - drag.startX
      const dy = y - drag.startY
      if (!drag.moved && dx * dx + dy * dy > 9) drag.moved = true
      if (drag.moved) {
        if (drag.hitId && data.positions[drag.hitId]) {
          const scale = viewRef.current.scale
          const deltaX = dx / scale
          const deltaY = dy / scale
          data.positions[drag.hitId].x = drag.startNodeX + deltaX
          data.positions[drag.hitId].y = drag.startNodeY + deltaY

          const affected = new Set<string>([drag.hitId])
          for (const [neighborId, start] of Object.entries(drag.connectedStarts)) {
            const pos = data.positions[neighborId]
            if (!pos) continue
            const pull = drag.pullById[neighborId] ?? 0.15
            pos.x = start.x + deltaX * pull
            pos.y = start.y + deltaY * pull
            affected.add(neighborId)
          }
          draggingNodesRef.current = affected

          const sampleNow = performance.now()
          const sampleDt = Math.max(0.008, (sampleNow - drag.lastSampleT) / 1000)
          const incX = (x - drag.lastX) / scale
          const incY = (y - drag.lastY) / scale
          const vx = (incX / sampleDt) * 0.72
          const vy = (incY / sampleDt) * 0.72
          const mainVel = networkEnsureVel(velocitiesRef.current, drag.hitId)
          mainVel.vx = vx
          mainVel.vy = vy
          for (const neighborId of affected) {
            if (neighborId === drag.hitId) continue
            const pull = drag.pullById[neighborId] ?? 0.15
            const nv = networkEnsureVel(velocitiesRef.current, neighborId)
            nv.vx = vx * pull
            nv.vy = vy * pull
          }
          drag.lastX = x
          drag.lastY = y
          drag.lastSampleT = sampleNow

          canvas.classList.add('network-canvas-grabbing')
        } else {
          viewRef.current.panX = drag.startPanX + dx
          viewRef.current.panY = drag.startPanY + dy
          canvas.classList.add('network-canvas-grabbing')
        }
        return
      }
    }

    const tSec = (performance.now() - animStartRef.current) / 1000
    const world = networkScreenToWorld(x, y, viewRef.current)
    const id = networkHitTest(world.x, world.y, data, tSec, tuningRef.current)
    if (id !== hoveredIdRef.current) hoveredIdRef.current = id
    canvas.classList.toggle('network-canvas-node', !!id)

    if (id) {
      const node = data.nodes.find(n => n.id === id)
      if (node) {
        const rect = canvas.getBoundingClientRect()
        setTooltip({
          node,
          x: e.clientX - rect.left,
          y: e.clientY - rect.top,
        })
      }
    } else {
      setTooltip(null)
    }
  }

  function handlePointerUp(e: React.PointerEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current
    const data = dataRef.current
    const drag = dragRef.current
    pointersRef.current.delete(e.pointerId)

    if (pointersRef.current.size < 2) {
      pinchRef.current = null
    }

    if (!canvas || !drag || drag.pointerId !== e.pointerId) {
      if (pointersRef.current.size === 0) {
        canvas?.classList.remove('network-canvas-grabbing')
      }
      return
    }

    canvas.releasePointerCapture(e.pointerId)
    canvas.classList.remove('network-canvas-grabbing')
    draggingNodesRef.current.clear()

    if (!drag.moved) {
      if (drag.hitId) {
        selectedIdRef.current = drag.hitId
        const n = data?.nodes.find(node => node.id === drag.hitId)
        if (n) {
          const bucket = buckets.find(b => b.id === drag.hitId)
          onSelect(bucket ?? { id: n.id, name: n.name, type: n.type })
        }
      } else {
        selectedIdRef.current = null
      }
    }

    dragRef.current = null
  }

  function handlePointerLeave() {
    if (hoveredIdRef.current !== null) hoveredIdRef.current = null
    canvasRef.current?.classList.remove('network-canvas-node')
    if (pointersRef.current.size === 0) setTooltip(null)
  }

  function handleDoubleClick() {
    viewRef.current = { panX: 0, panY: 0, scale: 1 }
    velocitiesRef.current = {}
  }

  return (
    <div className="network-page">
      <div className="network-top-bar">
        <div className="network-legend">
          {Object.keys(NODE_COLORS).map(type => (
            <span key={type} className="legend-item">
              <span className="legend-dot" style={{ background: getNetworkNodeColor(type) }} />
              {networkTypeLabel(type)}
            </span>
          ))}
          <span className="legend-item">
            <span className="legend-line legend-line-sim" />
            {t('network.semanticSimilar')}
          </span>
          <span className="legend-item">
            <span className="legend-line legend-line-rel" />
            {t('network.sleepRelation')}
          </span>
          <span className="legend-item">
            <span className="legend-line legend-line-both" />
            {t('network.both')}
          </span>
        </div>
        <div className="network-tuning-actions">
          <span className="network-legend-hint">{t('network.legend')}</span>
        </div>
      </div>
      <div className="network-canvas-wrap">
        {loading && <div className="network-overlay">{t('network.loading')}</div>}
        {error && <div className="network-overlay network-error">{error}</div>}
        <canvas
          ref={canvasRef}
          className="network-canvas"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerUp}
          onPointerLeave={handlePointerLeave}
          onDoubleClick={handleDoubleClick}
        />
        {tooltip && (
          <div
            className="network-tooltip"
            style={{ left: tooltip.x + 14, top: tooltip.y + 14 }}
          >
            <div className="network-tooltip-name">{tooltip.node.name}</div>
            <div className="network-tooltip-meta">
              {networkTypeLabel(tooltip.node.type)}
              {t('network.weight')}{tooltip.node.score.toFixed(2)}
              {tooltip.node.pinned ? t('network.pinned') : ''}
              {tooltip.node.resolved ? t('network.resolved') : ''}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
