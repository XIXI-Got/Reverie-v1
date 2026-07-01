import { useState } from 'react'
import { Brain, Lock, KeyRound, Loader2 } from 'lucide-react'
import { toast } from 'sonner'
import { auth, type AuthStatus } from '../lib/api'
import { ThemeToggle } from './ThemeToggle'
import { LanguageToggle } from './LanguageToggle'
import { useT } from '../contexts/LanguageContext'

interface AuthGateProps {
  status: AuthStatus
  onAuthenticated: () => void
}

export function AuthGate({ status, onAuthenticated }: AuthGateProps) {
  const { t } = useT()
  const [mode] = useState<'setup' | 'login'>(status.setup_needed ? 'setup' : 'login')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)

    if (mode === 'setup') {
      if (password.length < 6) {
        setError(t('auth.passwordMinLength'))
        return
      }
      if (password !== confirm) {
        setError(t('auth.passwordMismatch'))
        return
      }
    }

    setLoading(true)
    try {
      if (mode === 'setup') {
        await auth.setup(password)
        toast.success(t('auth.setupComplete'))
      } else {
        await auth.login(password)
        toast.success(t('auth.loginSuccess'))
      }
      onAuthenticated()
    } catch (err: any) {
      const msg = err?.message || t('common.operationFailed')
      setError(msg.includes('密码错误') ? t('auth.wrongPassword') : msg)
      toast.error(msg)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-[color:var(--bg)] flex items-center justify-center p-6">
      <div className="w-full max-w-md">
        <div className="flex flex-col items-center mb-8">
          <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-amber-500 via-amber-400 to-purple-400 flex items-center justify-center mb-4 shadow-glass">
            <Brain className="w-7 h-7 text-[#0f1117]" />
          </div>
          <div className="text-3xl font-semibold tracking-tighter">Reverie</div>
          <div className="text-xs text-reverie-text-muted mt-1">{t('auth.subtitle')}</div>
        </div>

        <div className="glass-card p-8 relative">
          <div className="absolute top-4 right-4 flex items-center gap-1">
            <LanguageToggle />
            <ThemeToggle />
          </div>

          <div className="flex items-center gap-3 mb-6">
            {mode === 'setup' ? (
              <KeyRound className="w-5 h-5 text-amber-400" />
            ) : (
              <Lock className="w-5 h-5 text-purple-400" />
            )}
            <div>
              <div className="font-semibold text-lg tracking-tight">
                {mode === 'setup' ? t('auth.setupTitle') : t('auth.loginTitle')}
              </div>
              <div className="text-xs text-reverie-text-muted">
                {mode === 'setup' ? t('auth.setupHint') : t('auth.loginHint')}
              </div>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs text-reverie-text-muted mb-1.5 ml-0.5">{t('auth.password')}</label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="input-glass"
                placeholder={t('auth.passwordPlaceholder')}
                autoFocus
                required
                minLength={6}
              />
            </div>

            {mode === 'setup' && (
              <div>
                <label className="block text-xs text-reverie-text-muted mb-1.5 ml-0.5">{t('auth.confirmPassword')}</label>
                <input
                  type="password"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  className="input-glass"
                  placeholder={t('auth.confirmPlaceholder')}
                  required
                />
              </div>
            )}

            {error && (
              <div className="text-sm text-red-400 bg-red-950/30 border border-red-900/50 rounded-lg px-3 py-2">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !password}
              className="btn-amber w-full justify-center disabled:opacity-60 disabled:cursor-not-allowed mt-2"
            >
              {loading ? (
                <span className="flex items-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin" /> {t('auth.processing')}
                </span>
              ) : mode === 'setup' ? (
                t('auth.createAndLogin')
              ) : (
                t('auth.loginButton')
              )}
            </button>
          </form>

          <div className="mt-6 pt-6 border-t border-white/10 text-[11px] text-center text-reverie-text-muted">
            {t('auth.footer')}
          </div>
        </div>

        <div className="text-center mt-6 text-[10px] text-reverie-text-muted tracking-widest">
          DARK GLASS · REACT + TAILWIND
        </div>
      </div>
    </div>
  )
}
