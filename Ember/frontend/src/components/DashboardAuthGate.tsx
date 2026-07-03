import { useState } from 'react'
import { auth } from '../lib/api'
import { useT } from '../contexts/LanguageContext'
import { LanguageToggle } from './LanguageToggle'

type DashboardAuthGateProps =
  | { connectFailed: true; onRetry: () => void; setupNeeded?: never; onAuth?: never }
  | { connectFailed?: false; setupNeeded: boolean; onAuth: () => void; onRetry?: never }

export function DashboardAuthGate(props: DashboardAuthGateProps) {
  const { t } = useT()
  const [pwd,  setPwd]  = useState('')
  const [pwd2, setPwd2] = useState('')
  const [err,  setErr]  = useState('')

  if (props.connectFailed) {
    return (
      <div className="auth-overlay">
        <div className="auth-card">
          <div className="auth-lang-toggle">
            <LanguageToggle />
          </div>
          <div className="auth-brand">{t('auth.brand')}</div>
          <div className="auth-sub">{t('auth.connectFailed')}</div>
          <button className="auth-btn" onClick={props.onRetry}>
            {t('auth.retry')}
          </button>
        </div>
      </div>
    )
  }

  const { setupNeeded, onAuth } = props

  async function handleSubmit() {
    setErr('')
    try {
      if (setupNeeded) {
        if (pwd.length < 6) { setErr(t('auth.passwordMin6')); return }
        if (pwd !== pwd2)   { setErr(t('auth.passwordMismatchShort')); return }
        await auth.setup(pwd)
      } else {
        await auth.login(pwd)
      }
      onAuth()
    } catch (e: any) {
      setErr(e.message || (setupNeeded ? t('auth.setupFailed') : t('auth.passwordError')))
    }
  }

  const onKey = (e: React.KeyboardEvent) => { if (e.key === 'Enter') handleSubmit() }

  return (
    <div className="auth-overlay">
      <div className="auth-card">
        <div className="auth-lang-toggle">
          <LanguageToggle />
        </div>
        <div className="auth-brand">{t('auth.brand')}</div>
        <div className="auth-sub">
          {setupNeeded ? t('auth.dashboardSetup') : t('auth.dashboardLogin')}
        </div>
        <input
          className="auth-input"
          type="password"
          placeholder={setupNeeded ? t('auth.setPasswordPlaceholder') : t('auth.accessPasswordPlaceholder')}
          value={pwd}
          onChange={e => setPwd(e.target.value)}
          onKeyDown={onKey}
          autoFocus
        />
        {setupNeeded && (
          <input
            className="auth-input"
            type="password"
            placeholder={t('auth.confirmPasswordShort')}
            value={pwd2}
            onChange={e => setPwd2(e.target.value)}
            onKeyDown={onKey}
          />
        )}
        <button className="auth-btn" onClick={handleSubmit}>
          {setupNeeded ? t('auth.setupAndEnter') : t('auth.enter')}
        </button>
        {err && <div className="auth-err">{err}</div>}
      </div>
    </div>
  )
}
