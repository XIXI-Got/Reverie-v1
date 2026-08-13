import { useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

export function BudgetUsageDebugPanel() {
  const { t } = useT()
  const { data, isLoading } = useQuery({
    queryKey: ['budget-usage'],
    queryFn: () => api.getContextBudgetUsage(),
  })

  if (isLoading) return <div className="loading-text">{t('common.loading')}</div>
  if (!data?.count) return <div className="config-hint">{t('config.budgetUsageEmpty')}</div>

  return (
    <div className="budget-usage-debug">
      <div className="config-grid">
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetUsageSamples')}</div>
          <div className="config-cell-val">{data.count}</div>
        </div>
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetUsageAvgTokens')}</div>
          <div className="config-cell-val">{data.avg_final_tokens}</div>
        </div>
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetUsageAvgShare')}</div>
          <div className="config-cell-val">{data.avg_share_pct}%</div>
        </div>
      </div>
    </div>
  )
}
