import { useT } from '../../contexts/LanguageContext'

export function LoadingBlock({ label }: { label?: string }) {
  const { t } = useT()
  return <div className="async-state async-state--loading">{label ?? t('common.loading')}</div>
}

export function EmptyBlock({ label }: { label: string }) {
  return <div className="async-state async-state--empty">{label}</div>
}

export function ErrorBlock({ label, onRetry }: { label: string; onRetry?: () => void }) {
  const { t } = useT()
  return (
    <div className="async-state async-state--error">
      <span>{label}</span>
      {onRetry && (
        <button type="button" className="config-btn config-btn-sm" onClick={onRetry}>
          {t('auth.retry')}
        </button>
      )}
    </div>
  )
}
