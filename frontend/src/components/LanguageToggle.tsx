import { useT } from '../contexts/LanguageContext'

export function LanguageToggle() {
  const { lang, setLang, t } = useT()

  return (
    <button
      onClick={() => setLang(lang === 'zh' ? 'en' : 'zh')}
      className="theme-toggle lang-toggle"
      title={t('common.languageToggle')}
      aria-label={t('common.languageToggle')}
    >
      <span className="lang-toggle-label">
        <span className={lang === 'zh' ? 'lang-active' : 'lang-inactive'}>中</span>
        <span className="lang-sep">/</span>
        <span className={lang === 'en' ? 'lang-active' : 'lang-inactive'}>EN</span>
      </span>
    </button>
  )
}
