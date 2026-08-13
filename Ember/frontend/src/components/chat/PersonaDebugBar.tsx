import { useState } from 'react'
import type { PersonaInjectionDebug } from '../../lib/api'
import { useT } from '../../contexts/LanguageContext'

function sourceLabel(
  source: PersonaInjectionDebug['source'],
  t: (key: string) => string,
): string {
  if (source === 'group') return t('chat.personaSourceGroup')
  if (source === 'calibration') return t('chat.personaSourceCalibration')
  return t('chat.personaSourceDefault')
}

function positionLabel(
  position: string | undefined,
  gapTurns: number | undefined,
  t: (key: string, params?: Record<string, string | number>) => string,
): string {
  if (position === 'mid_stack') {
    return t('chat.personaPositionMidStack', { n: gapTurns ?? 1 })
  }
  return t('chat.personaPositionNone')
}

export function PersonaDebugBar({ injection }: { injection: PersonaInjectionDebug | null }) {
  const { t, formatTime } = useT()
  const [open, setOpen] = useState(true)

  if (!injection?.injected) return null

  return (
    <div className={`chat-persona-debug${open ? ' open' : ''}`}>
      <button
        type="button"
        className="chat-persona-debug-toggle"
        aria-expanded={open}
        onClick={() => setOpen(o => !o)}
      >
        {t('chat.personaDebugTitle')}
        <span className="chat-persona-debug-chevron" aria-hidden>{open ? '?' : '?'}</span>
      </button>
      {open && (
        <div className="chat-persona-debug-body">
          <div className="chat-persona-debug-row">
            <span className="chat-persona-debug-label">{t('chat.personaSource')}</span>
            <span>{sourceLabel(injection.source, t)}</span>
          </div>
          <div className="chat-persona-debug-row">
            <span className="chat-persona-debug-label">{t('chat.personaPosition')}</span>
            <span>{positionLabel(injection.injection_position, injection.gap_turns, t)}</span>
          </div>
          {injection.wrap && injection.wrap !== 'memory_block' ? (
            <div className="chat-persona-debug-row">
              <span className="chat-persona-debug-label">{t('chat.personaWrap')}</span>
              <span>
                {injection.wrap === 'fresh_page'
                  ? t('chat.personaWrapFreshPage')
                  : t('chat.personaWrapStandalone')}
              </span>
            </div>
          ) : null}
          <div className="chat-persona-debug-block">
            <div className="chat-persona-debug-label">{t('chat.personaAnchor')}</div>
            <pre className="chat-persona-debug-pre">{injection.anchor}</pre>
          </div>
          {injection.constraints_text ? (
            <div className="chat-persona-debug-block">
              <div className="chat-persona-debug-label">{t('chat.personaConstraints')}</div>
              <pre className="chat-persona-debug-pre">{injection.constraints_text}</pre>
            </div>
          ) : null}
          {injection.adopted_at ? (
            <div className="chat-persona-debug-row">
              <span className="chat-persona-debug-label">{t('chat.personaAdoptedAt')}</span>
              <span>{formatTime(new Date(injection.adopted_at))}</span>
            </div>
          ) : null}
          {injection.calibration_score != null ? (
            <div className="chat-persona-debug-row">
              <span className="chat-persona-debug-label">{t('chat.personaCalibrationScore')}</span>
              <span>{Math.round(injection.calibration_score)}</span>
            </div>
          ) : null}
        </div>
      )}
    </div>
  )
}
