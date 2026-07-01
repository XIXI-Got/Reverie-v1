import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'
import { useT } from '../contexts/LanguageContext'

interface Props {
  children: ReactNode
  fallback?: (error: Error, errorInfo: ErrorInfo) => ReactNode
}

interface State {
  hasError: boolean
  error: Error | null
  errorInfo: ErrorInfo | null
}

function ErrorBoundaryFallback({
  error,
  errorInfo,
  onReset,
}: {
  error: Error
  errorInfo: ErrorInfo | null
  onReset: () => void
}) {
  const { t } = useT()

  return (
    <div className="min-h-screen flex items-center justify-center p-6" style={{ background: 'var(--bg)' }}>
      <div className="glass-card max-w-3xl w-full p-8">
        <div className="flex items-center gap-3 mb-4">
          <div className="w-10 h-10 rounded-xl bg-red-500/20 flex items-center justify-center text-red-400">
            !
          </div>
          <div>
            <div className="text-xl font-semibold text-red-400 tracking-tight">{t('error.renderFailed')}</div>
            <div className="text-sm text-reverie-text-secondary">{t('error.caughtByBoundary')}</div>
          </div>
        </div>

        <div className="bg-black/40 border border-red-900/50 rounded-lg p-4 mb-4 font-mono text-sm text-red-300 overflow-auto max-h-[240px]">
          <div className="font-bold mb-1 text-red-400">{error.name}: {error.message}</div>
          <pre className="whitespace-pre-wrap text-xs opacity-80">{error.stack}</pre>
        </div>

        {errorInfo && (
          <details className="mb-6">
            <summary className="cursor-pointer text-xs text-reverie-text-muted hover:text-reverie-text-secondary">
              {t('error.viewComponentStack')}
            </summary>
            <pre className="mt-2 text-[11px] bg-black/30 p-3 rounded overflow-auto max-h-48 text-amber-200/70">
              {errorInfo.componentStack}
            </pre>
          </details>
        )}

        <div className="flex gap-3">
          <button onClick={onReset} className="btn-purple">
            {t('error.retryReset')}
          </button>
          <button onClick={() => window.location.reload()} className="btn-amber">
            {t('error.reloadPage')}
          </button>
        </div>

        <div className="mt-6 pt-6 border-t border-white/10 text-[11px] text-reverie-text-muted">
          {t('error.consoleHint')}
        </div>
      </div>
    </div>
  )
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = { hasError: false, error: null, errorInfo: null }
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('Reverie Dashboard ErrorBoundary caught an error:', error, errorInfo)
    this.setState({ errorInfo })
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null, errorInfo: null })
  }

  render() {
    if (this.state.hasError && this.state.error) {
      const { error, errorInfo } = this.state

      if (this.props.fallback) {
        return this.props.fallback(error, errorInfo!)
      }

      return (
        <ErrorBoundaryFallback
          error={error}
          errorInfo={errorInfo}
          onReset={this.handleReset}
        />
      )
    }

    return this.props.children
  }
}
