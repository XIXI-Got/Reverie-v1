import { useState, useEffect, useLayoutEffect, useRef, useCallback } from 'react'
import { useT } from '../contexts/LanguageContext'
import { api } from '../lib/api'

export type MascotState = 'idle' | 'sleeping' | 'wandering'

export function modeToMascotState(mode?: string): MascotState {
  const m = (mode || 'companion').toLowerCase()
  if (m === 'sleep' || m === 'transient') return 'sleeping'
  if (m === 'wander' || m === 'playful') return 'wandering'
  return 'idle'
}

export function useMascotState(pollMs = 30_000): MascotState {
  const [state, setState] = useState<MascotState>('idle')

  useEffect(() => {
    let cancelled = false
    const refresh = () => {
      api.getSession()
        .then(s => { if (!cancelled) setState(modeToMascotState(s?.mode)) })
        .catch(() => {})
    }
    refresh()
    const id = setInterval(refresh, pollMs)
    return () => { cancelled = true; clearInterval(id) }
  }, [pollMs])

  return state
}

type EyeOffset = { x: number; y: number }

interface FloatParticle {
  id: number
  char: string
  x: number
  y: number
}

const CLICK_BLINK_MS = 220
const STAR_LIFETIME_MS = 3000

const EYE_CENTER = { x: 341, y: 252 }
const EYE_MAX = 4.5
const EYE_SMOOTH = 0.14
const DOUBLE_CLICK_MS = 280
const LONG_PRESS_MS = 480
const MASCOT_SIZE_SCALE = 4.5
const MASCOT_BASE = { full: { w: 119, h: 84 }, compact: { w: 84, h: 59 } } as const
const HOVER_STAR_INTERVAL_MS = 720

function MascotHamsterSvg({
  state,
  blinking,
  compact,
  sizeScale = 1,
  svgRef,
  pupilsRef,
  ariaLabel,
}: {
  state: MascotState
  blinking: boolean
  compact?: boolean
  sizeScale?: number
  svgRef: React.RefObject<SVGSVGElement | null>
  pupilsRef: React.RefObject<SVGGElement | null>
  ariaLabel: string
}) {
  const base = compact ? MASCOT_BASE.compact : MASCOT_BASE.full
  const scale = MASCOT_SIZE_SCALE * sizeScale
  const w = base.w * scale
  const h = base.h * scale
  const asleep = state === 'sleeping'

  return (
    <svg
      ref={svgRef}
      className="mascot-svg"
      width={w}
      height={h}
      viewBox="0 0 680 480"
      xmlns="http://www.w3.org/2000/svg"
      role="img"
      aria-label={ariaLabel}
    >
      <ellipse className="mascot-shadow" cx="340" cy="368" rx="58" ry="8" />
      <g className="mascot-body">
        <g>
          <ellipse cx="392" cy="292" rx="10" ry="15" fill="#C96B45" transform="rotate(18, 392, 292)" />
          <ellipse cx="400" cy="282" rx="7" ry="10" fill="#DB8060" transform="rotate(25, 400, 282)" />
        </g>
        <ellipse cx="340" cy="300" rx="72" ry="78" fill="#CB6B42" />
        <ellipse cx="340" cy="310" rx="44" ry="50" fill="#DC8060" opacity="0.55" />
        <g>
          <ellipse cx="292" cy="236" rx="18" ry="22" fill="#CB6B42" />
          <ellipse cx="292" cy="238" rx="10" ry="13" fill="#E8A090" opacity="0.7" />
        </g>
        <g>
          <ellipse cx="388" cy="236" rx="18" ry="22" fill="#CB6B42" />
          <ellipse cx="388" cy="238" rx="10" ry="13" fill="#E8A090" opacity="0.7" />
        </g>
        <ellipse cx="340" cy="258" rx="62" ry="58" fill="#CB6B42" />
        <ellipse cx="332" cy="248" rx="28" ry="22" fill="#DC8060" opacity="0.28" />
        <ellipse cx="310" cy="252" rx="16" ry="17" fill="white" />
        <ellipse cx="370" cy="252" rx="16" ry="17" fill="white" />
        {asleep ? (
          <>
            <path className="mascot-eye-closed" d="M298 256 Q312 246 326 256" stroke="#2A1F12" strokeWidth="3" strokeLinecap="round" fill="none" />
            <path className="mascot-eye-closed" d="M358 256 Q372 246 386 256" stroke="#2A1F12" strokeWidth="3" strokeLinecap="round" fill="none" />
          </>
        ) : (
          <g ref={pupilsRef} className="mascot-pupils">
            {blinking ? (
              <>
                <path className="mascot-eye-closed" d="M298 256 Q312 246 326 256" stroke="#2A1F12" strokeWidth="3" strokeLinecap="round" fill="none" />
                <path className="mascot-eye-closed" d="M358 256 Q372 246 386 256" stroke="#2A1F12" strokeWidth="3" strokeLinecap="round" fill="none" />
              </>
            ) : (
              <>
                <g className="mascot-eye mascot-eye-left">
                  <ellipse cx="312" cy="254" rx="9" ry="10" fill="#2A1F12" />
                  <ellipse className="mascot-eye-shine-main" cx="316" cy="250" rx="4" ry="4" fill="white" opacity="0.75" />
                  <ellipse className="mascot-eye-shine-sub" cx="309" cy="258" rx="2" ry="2" fill="white" opacity="0.45" />
                  <ellipse className="mascot-eye-sparkle mascot-eye-sparkle-a" cx="318" cy="247" rx="2.2" ry="2.2" fill="white" opacity="0" />
                  <ellipse className="mascot-eye-sparkle mascot-eye-sparkle-b" cx="306" cy="255" rx="1.8" ry="1.8" fill="white" opacity="0" />
                </g>
                <g className="mascot-eye mascot-eye-right">
                  <ellipse cx="372" cy="254" rx="9" ry="10" fill="#2A1F12" />
                  <ellipse className="mascot-eye-shine-main" cx="376" cy="250" rx="4" ry="4" fill="white" opacity="0.75" />
                  <ellipse className="mascot-eye-shine-sub" cx="369" cy="258" rx="2" ry="2" fill="white" opacity="0.45" />
                  <ellipse className="mascot-eye-sparkle mascot-eye-sparkle-a" cx="374" cy="247" rx="2.2" ry="2.2" fill="white" opacity="0" />
                  <ellipse className="mascot-eye-sparkle mascot-eye-sparkle-b" cx="366" cy="255" rx="1.8" ry="1.8" fill="white" opacity="0" />
                </g>
              </>
            )}
          </g>
        )}
        <ellipse className="mascot-cheek" cx="296" cy="268" rx="13" ry="8" fill="#E87060" opacity="0.42" />
        <ellipse className="mascot-cheek" cx="384" cy="268" rx="13" ry="8" fill="#E87060" opacity="0.42" />
        <ellipse cx="340" cy="274" rx="7" ry="5" fill="#A04830" />
        <ellipse cx="338" cy="272" rx="3" ry="2" fill="#C06050" opacity="0.5" />
        <path d="M328 283 Q340 292 352 283" stroke="#A04830" strokeWidth="2.2" strokeLinecap="round" fill="none" />
        <ellipse cx="276" cy="308" rx="16" ry="12" fill="#CB6B42" transform="rotate(-20, 276, 308)" />
        <ellipse cx="276" cy="312" rx="10" ry="7" fill="#DC8060" opacity="0.5" transform="rotate(-20, 276, 312)" />
        <ellipse cx="404" cy="308" rx="16" ry="12" fill="#CB6B42" transform="rotate(20, 404, 308)" />
        <ellipse cx="404" cy="312" rx="10" ry="7" fill="#DC8060" opacity="0.5" transform="rotate(20, 404, 312)" />
        <ellipse cx="316" cy="362" rx="20" ry="14" fill="#B85C35" />
        <ellipse cx="364" cy="362" rx="20" ry="14" fill="#B85C35" />
        <ellipse cx="316" cy="368" rx="14" ry="8" fill="#A04830" />
        <ellipse cx="364" cy="368" rx="14" ry="8" fill="#A04830" />
        <ellipse cx="310" cy="370" rx="4" ry="3" fill="#8A3820" opacity="0.5" />
        <ellipse cx="316" cy="372" rx="4" ry="3" fill="#8A3820" opacity="0.5" />
        <ellipse cx="322" cy="370" rx="4" ry="3" fill="#8A3820" opacity="0.5" />
        <ellipse cx="358" cy="370" rx="4" ry="3" fill="#8A3820" opacity="0.5" />
        <ellipse cx="364" cy="372" rx="4" ry="3" fill="#8A3820" opacity="0.5" />
        <ellipse cx="370" cy="370" rx="4" ry="3" fill="#8A3820" opacity="0.5" />
      </g>
      <line className="mascot-ground" x1="200" y1="372" x2="480" y2="372" strokeWidth="2" strokeLinecap="round" />
    </svg>
  )
}

export function ClaudeMascot({
  state,
  onDoubleClick,
  onClickHint,
  compact,
  sizeScale = 1,
}: {
  state: MascotState
  onDoubleClick?: () => void
  onClickHint?: () => void
  compact?: boolean
  sizeScale?: number
}) {
  const { t } = useT()
  const wrapRef = useRef<HTMLDivElement>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const pupilsRef = useRef<SVGGElement>(null)
  const clickTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const blinkTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const clickBlinkTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const starTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const starsLayerRef = useRef<HTMLDivElement>(null)
  const holdTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const starIndexRef = useRef(0)
  const heartIdRef = useRef(0)
  const eyeTargetRef = useRef<EyeOffset>({ x: 0, y: 0 })
  const eyeCurrentRef = useRef<EyeOffset>({ x: 0, y: 0 })
  const eyeRafRef = useRef<number | null>(null)
  const hoveringRef = useRef(false)
  const blinkingRef = useRef(false)
  const holdingRef = useRef(false)
  const suppressJumpRef = useRef(false)

  const [blinking, setBlinking] = useState(false)
  const [jumping, setJumping] = useState(false)
  const [holding, setHolding] = useState(false)
  const [jumpHearts, setJumpHearts] = useState<FloatParticle[]>([])
  const [eyeFollowEnabled, setEyeFollowEnabled] = useState(false)

  blinkingRef.current = blinking
  holdingRef.current = holding

  const scheduleBlink = useCallback(() => {
    if (state !== 'idle') return
    const delay = 3000 + Math.random() * 3000
    blinkTimerRef.current = setTimeout(() => {
      setBlinking(true)
      setTimeout(() => {
        setBlinking(false)
        scheduleBlink()
      }, 180)
    }, delay)
  }, [state])

  const triggerClickBlink = useCallback(() => {
    if (state === 'sleeping') return
    if (blinkTimerRef.current) {
      clearTimeout(blinkTimerRef.current)
      blinkTimerRef.current = null
    }
    if (clickBlinkTimerRef.current) {
      clearTimeout(clickBlinkTimerRef.current)
      clickBlinkTimerRef.current = null
    }
    setBlinking(true)
    clickBlinkTimerRef.current = setTimeout(() => {
      clickBlinkTimerRef.current = null
      setBlinking(false)
      if (state === 'idle') scheduleBlink()
    }, CLICK_BLINK_MS)
  }, [state, scheduleBlink])

  useEffect(() => {
    if (blinkTimerRef.current) clearTimeout(blinkTimerRef.current)
    if (state === 'idle') scheduleBlink()
    else setBlinking(false)
    return () => {
      if (blinkTimerRef.current) clearTimeout(blinkTimerRef.current)
    }
  }, [state, scheduleBlink])

  useEffect(() => {
    const coarse = window.matchMedia('(pointer: coarse)').matches
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    setEyeFollowEnabled(!coarse && !reduced)
  }, [])

  const stopEyeLoop = useCallback(() => {
    if (eyeRafRef.current != null) {
      cancelAnimationFrame(eyeRafRef.current)
      eyeRafRef.current = null
    }
  }, [])

  const applyPupilOffset = useCallback((x: number, y: number) => {
    const pupils = pupilsRef.current
    if (pupils) pupils.setAttribute('transform', `translate(${x} ${y})`)
  }, [])

  useLayoutEffect(() => {
    const c = eyeCurrentRef.current
    applyPupilOffset(c.x, c.y)
  })

  const startEyeLoop = useCallback(() => {
    if (eyeRafRef.current != null) return
    const tick = () => {
      const cur = eyeCurrentRef.current
      const tgt = eyeTargetRef.current
      const nx = cur.x + (tgt.x - cur.x) * EYE_SMOOTH
      const ny = cur.y + (tgt.y - cur.y) * EYE_SMOOTH
      const next = { x: nx, y: ny }
      eyeCurrentRef.current = next
      applyPupilOffset(nx, ny)
      const tracking = hoveringRef.current && !blinkingRef.current
      if (tracking || Math.hypot(tgt.x - nx, tgt.y - ny) > 0.03) {
        eyeRafRef.current = requestAnimationFrame(tick)
      } else {
        eyeRafRef.current = null
      }
    }
    eyeRafRef.current = requestAnimationFrame(tick)
  }, [applyPupilOffset])

  const updateEyeTarget = useCallback((clientX: number, clientY: number) => {
    if (blinkingRef.current) return
    const wrap = wrapRef.current
    if (!wrap) return
    const rect = wrap.getBoundingClientRect()
    if (rect.width < 1 || rect.height < 1) return
    const vx = ((clientX - rect.left) / rect.width) * 680
    const vy = ((clientY - rect.top) / rect.height) * 480
    const dx = vx - EYE_CENTER.x
    const dy = vy - EYE_CENTER.y
    const len = Math.hypot(dx, dy)
    if (len < 3) {
      eyeTargetRef.current = { x: 0, y: 0 }
      return
    }
    const s = Math.min(EYE_MAX, len * 0.22)
    eyeTargetRef.current = { x: (dx / len) * s, y: (dy / len) * s }
  }, [])

  const handlePointerMove = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    if (!eyeFollowEnabled || state === 'sleeping') return
    updateEyeTarget(e.clientX, e.clientY)
    startEyeLoop()
  }, [eyeFollowEnabled, state, startEyeLoop, updateEyeTarget])

  const clearHoverStars = useCallback(() => {
    if (starTimerRef.current) {
      clearTimeout(starTimerRef.current)
      starTimerRef.current = null
    }
    starIndexRef.current = 0
    starsLayerRef.current?.replaceChildren()
  }, [])

  const scheduleHoverStar = useCallback(() => {
    if (!hoveringRef.current) return
    const layer = starsLayerRef.current
    if (!layer) return
    const idx = starIndexRef.current
    starIndexRef.current += 1
    const x = 14 + (idx % 5) * 15 + Math.random() * 6
    const y = 2 + Math.random() * 14
    const el = document.createElement('span')
    el.className = 'mascot-hover-star'
    el.setAttribute('aria-hidden', 'true')
    el.textContent = '✦'
    el.style.left = `${x}%`
    el.style.top = `${y}%`
    const remove = () => el.remove()
    el.addEventListener('animationend', remove, { once: true })
    setTimeout(remove, STAR_LIFETIME_MS)
    layer.appendChild(el)
    starTimerRef.current = setTimeout(scheduleHoverStar, HOVER_STAR_INTERVAL_MS)
  }, [])

  const spawnJumpHearts = useCallback(() => {
    const spots = [
      { x: 32, y: 8 },
      { x: 48, y: 4 },
      { x: 62, y: 10 },
    ]
    spots.forEach((spot, i) => {
      const id = ++heartIdRef.current
      setTimeout(() => {
        setJumpHearts(prev => [...prev, { id, char: '♡', ...spot }])
        setTimeout(() => setJumpHearts(prev => prev.filter(h => h.id !== id)), 900)
      }, i * 80)
    })
  }, [])

  const clearHold = useCallback(() => {
    if (holdTimerRef.current) {
      clearTimeout(holdTimerRef.current)
      holdTimerRef.current = null
    }
    setHolding(false)
  }, [])

  const handlePointerEnter = useCallback(() => {
    hoveringRef.current = true
    clearHoverStars()
    hoveringRef.current = true
    scheduleHoverStar()
  }, [clearHoverStars, scheduleHoverStar])

  const handlePointerLeave = useCallback(() => {
    hoveringRef.current = false
    eyeTargetRef.current = { x: 0, y: 0 }
    startEyeLoop()
    clearHoverStars()
    clearHold()
  }, [clearHold, clearHoverStars, startEyeLoop])

  const handlePointerDown = useCallback(() => {
    triggerClickBlink()
    clearHold()
    suppressJumpRef.current = false
    holdTimerRef.current = setTimeout(() => {
      setHolding(true)
      suppressJumpRef.current = true
    }, LONG_PRESS_MS)
  }, [clearHold, triggerClickBlink])

  const handlePointerUp = useCallback(() => {
    clearHold()
  }, [clearHold])

  const triggerJump = useCallback(() => {
    setJumping(true)
    spawnJumpHearts()
    setTimeout(() => setJumping(false), 420)
  }, [spawnJumpHearts])

  const handleClick = useCallback(() => {
    if (clickTimerRef.current) clearTimeout(clickTimerRef.current)
    clickTimerRef.current = setTimeout(() => {
      clickTimerRef.current = null
      const wasLongPress = suppressJumpRef.current
      suppressJumpRef.current = false
      if (!wasLongPress) triggerJump()
      onClickHint?.()
    }, DOUBLE_CLICK_MS)
  }, [onClickHint, triggerJump])

  const handleDoubleClick = useCallback(() => {
    if (clickTimerRef.current) {
      clearTimeout(clickTimerRef.current)
      clickTimerRef.current = null
    }
    clearHold()
    onDoubleClick?.()
  }, [clearHold, onDoubleClick])

  useEffect(() => () => {
    if (clickTimerRef.current) clearTimeout(clickTimerRef.current)
    if (blinkTimerRef.current) clearTimeout(blinkTimerRef.current)
    if (clickBlinkTimerRef.current) clearTimeout(clickBlinkTimerRef.current)
    if (starTimerRef.current) clearTimeout(starTimerRef.current)
    if (holdTimerRef.current) clearTimeout(holdTimerRef.current)
    stopEyeLoop()
  }, [stopEyeLoop])

  return (
    <div
      ref={wrapRef}
      className={[
        'mascot-wrap',
        compact ? 'mascot-wrap-compact' : '',
        jumping ? 'mascot-jump' : '',
        holding ? 'mascot-holding' : '',
        `mascot-state-${state}`,
      ].filter(Boolean).join(' ')}
      data-state={state}
      onClick={handleClick}
      onDoubleClick={handleDoubleClick}
      onPointerEnter={handlePointerEnter}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      onPointerDown={handlePointerDown}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      title={onDoubleClick ? t('home.doubleClickHint') : undefined}
    >
      {state === 'sleeping' && (
        <span className="mascot-zzz" aria-hidden="true">zzz</span>
      )}
      <div ref={starsLayerRef} className="mascot-stars-layer" aria-hidden="true" />
      {jumpHearts.map((h) => (
        <span
          key={`heart-${h.id}`}
          className="mascot-jump-heart"
          style={{ left: `${h.x}%`, top: `${h.y}%` }}
          aria-hidden="true"
        >
          {h.char}
        </span>
      ))}
      <MascotHamsterSvg
        svgRef={svgRef}
        pupilsRef={pupilsRef}
        state={state}
        blinking={blinking}
        compact={compact}
        sizeScale={sizeScale}
        ariaLabel={t('home.mascotLabel')}
      />
    </div>
  )
}
