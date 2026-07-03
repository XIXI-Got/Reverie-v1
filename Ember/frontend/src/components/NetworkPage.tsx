import { useState, useEffect, useCallback, useRef } from 'react'
import { api, type BucketMeta, type NetworkNode, type NetworkEdge } from '../lib/api'
import {
  NODE_COLORS,
  NETWORK_MIN_SPEED,
  NETWORK_TUNING_DEFAULTS,
  getNetworkNodeColor,
  hexToRgba,
  networkCanvasPoint,
  networkCollectDragNeighbors,
  networkComputeInitialLayout,
  networkDrawPos,
  networkEdgeKey,
  networkEdgeWeight,
  networkEnsureVel,
  networkGetFocusSets,
  networkHasMotion,
  networkHitTest,
  networkLayoutTuning,
  networkNodeGlow,
  networkNodeRadius,
  networkPinchDistance,
  networkPinchMidpoint,
  networkScreenToWorld,
  networkStepPhysics,
  readCssVar,
  type NetworkTuning,
  type NetworkVel,
  type NetworkView,
} from '../lib/forceGraph'
import { useT } from '../contexts/LanguageContext'
import { useIsMobile } from '../lib/useIsMobile'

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
  const animActiveRef = useRef(false)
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

  const settleLayout = useCallback((nodes: NetworkNode[], edges: NetworkEdge[], positions: Record<string, { x: number; y: number }>, tuning: NetworkTuning) => {
    const emptyDrag = new Set<string>()
    const v0: Record<string, NetworkVel> = {}
    for (let iter = 0; iter < 80; iter++) {
      networkStepPhysics({ nodes, edges, positions }, v0, 0.022, emptyDrag, tuning)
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

  const needsAnimation = useCallback(() => {
    if (dragRef.current || pinchRef.current || draggingNodesRef.current.size > 0) return true
    if (dataRef.current && networkHasMotion(velocitiesRef.current)) return true
    return false
  }, [])

  const wakeAnimation = useCallback(() => {
    if (animActiveRef.current) return
    animActiveRef.current = true
    lastTickRef.current = performance.now()
    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - lastTickRef.current) / 1000)
      lastTickRef.current = now
      const hasMotion = dataRef.current && !dragRef.current && networkHasMotion(velocitiesRef.current)
      if (hasMotion) {
        networkStepPhysics(dataRef.current!, velocitiesRef.current, dt, draggingNodesRef.current, tuningRef.current)
      }
      if (dataRef.current) draw(now)
      if (needsAnimation()) {
        animFrameRef.current = requestAnimationFrame(tick)
      } else {
        animActiveRef.current = false
        animFrameRef.current = null
      }
    }
    animFrameRef.current = requestAnimationFrame(tick)
  }, [draw, needsAnimation])

  useEffect(() => {
    wakeAnimation()
    return () => {
      if (animFrameRef.current !== null) cancelAnimationFrame(animFrameRef.current)
      animActiveRef.current = false
    }
  }, [wakeAnimation])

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
        draw()
        wakeAnimation()
      })
      .catch(e => {
        if (!cancelled) {
          setError(e.message || t('network.loadFailed'))
          setLoading(false)
        }
      })
    return () => { cancelled = true }
  }, [settleLayout, isMobile, t, draw, wakeAnimation])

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
      draw()
      wakeAnimation()
    }

    canvas.addEventListener('wheel', onWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', onWheel)
  }, [draw, wakeAnimation])

  useEffect(() => {
    const onResize = () => {
      draw()
      wakeAnimation()
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [draw, wakeAnimation])

  function handlePointerDown(e: React.PointerEvent<HTMLCanvasElement>) {
    const data = dataRef.current
    const canvas = canvasRef.current
    if (!data || !canvas || loading) return

    wakeAnimation()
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
      wakeAnimation()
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
      wakeAnimation()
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
    if (id !== hoveredIdRef.current) {
      hoveredIdRef.current = id
      draw()
      wakeAnimation()
    }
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
      wakeAnimation()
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
        draw()
      } else {
        selectedIdRef.current = null
        draw()
      }
    }

    dragRef.current = null
    wakeAnimation()
  }

  function handlePointerLeave() {
    if (hoveredIdRef.current !== null) {
      hoveredIdRef.current = null
      draw()
    }
    canvasRef.current?.classList.remove('network-canvas-node')
    if (pointersRef.current.size === 0) setTooltip(null)
  }

  function handleDoubleClick() {
    viewRef.current = { panX: 0, panY: 0, scale: 1 }
    velocitiesRef.current = {}
    draw()
    wakeAnimation()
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
