import { useState } from 'react'
import { ClaudeMascot, useMascotState } from './ClaudeMascot'
import { useT } from '../contexts/LanguageContext'

const PARTICLES = [
  { char: '0',  left: 12, top: 18, size: 18, dur: 5.2, delay: 0.0, dx:  6, dy: -8 },
  { char: '1',  left: 28, top: 32, size: 14, dur: 4.8, delay: 0.6, dx: -5, dy: -6 },
  { char: '{',  left: 48, top: 15, size: 20, dur: 6.1, delay: 1.1, dx:  8, dy: -10 },
  { char: '1',  left: 64, top: 42, size: 15, dur: 5.5, delay: 0.3, dx: -4, dy:  7 },
  { char: '0',  left: 78, top: 22, size: 16, dur: 4.4, delay: 1.8, dx:  5, dy: -5 },
  { char: '}',  left: 88, top: 58, size: 22, dur: 6.8, delay: 0.9, dx: -7, dy:  6 },
  { char: '1',  left: 20, top: 68, size: 13, dur: 4.0, delay: 2.2, dx:  4, dy: -9 },
  { char: ';',  left: 38, top: 75, size: 17, dur: 5.9, delay: 0.5, dx: -6, dy:  5 },
  { char: '0',  left: 55, top: 62, size: 14, dur: 4.7, delay: 1.4, dx:  7, dy: -7 },
  { char: '1',  left: 72, top: 78, size: 12, dur: 5.3, delay: 0.2, dx: -3, dy:  8 },
  { char: '1',  left: 92, top: 35, size: 15, dur: 4.9, delay: 1.7, dx:  5, dy: -6 },
  { char: '0',  left:  6, top: 50, size: 20, dur: 6.3, delay: 0.8, dx: -8, dy:  4 },
  { char: '1',  left: 44, top: 88, size: 13, dur: 4.5, delay: 2.0, dx:  6, dy: -5 },
  { char: '{',  left: 82, top: 12, size: 18, dur: 5.7, delay: 1.3, dx: -5, dy: -8 },
  { char: '/',  left: 32, top: 55, size: 16, dur: 5.0, delay: 0.7, dx:  4, dy:  7 },
]

export function HomePage({ onEnterChat }: { onEnterChat: () => void }) {
  const { t } = useT()
  const mascotState = useMascotState()
  const [showHint, setShowHint] = useState(false)

  const tagline =
    mascotState === 'sleeping'  ? t('home.taglineSleeping')
    : mascotState === 'wandering' ? t('home.taglineWandering')
    : t('home.taglineIdle')

  return (
    <div className="home-stage">
      {PARTICLES.map((p, i) => (
        <span
          key={i}
          className="home-particle"
          style={{
            left: `${p.left}%`,
            top:  `${p.top}%`,
            fontSize: `${p.size}px`,
            animationDuration: `${p.dur}s`,
            animationDelay: `${p.delay}s`,
            ['--dx' as string]: `${p.dx}px`,
            ['--dy' as string]: `${p.dy}px`,
          }}
        >
          {p.char}
        </span>
      ))}

      <div className="home-center">
        <h1 className="home-hero-title">REVERIE</h1>
        <div className="home-tagline">{tagline}</div>
        <div className="home-mascot-slot">
          <ClaudeMascot
            state={mascotState}
            sizeScale={0.9}
            onDoubleClick={onEnterChat}
            onClickHint={() => setShowHint(true)}
          />
          {showHint && (
            <div className="home-hint" onAnimationEnd={() => setShowHint(false)}>
              {t('home.doubleClickHint')}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
