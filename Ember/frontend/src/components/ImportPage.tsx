import { ImportMemoryPanel } from './ImportMemoryPanel'
import { useT } from '../contexts/LanguageContext'

/** Unified import entry (#38) �� VaultImportFlow body on a top-level page. */
export function ImportPage() {
  const { t } = useT()

  return (
    <div className="page import-page">
      <h2 className="page-title">{t('import.title')}</h2>
      <p className="config-hint">{t('import.pageHint')}</p>
      <ImportMemoryPanel embedded />
    </div>
  )
}
