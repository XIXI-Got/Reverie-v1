import { createRoot } from 'react-dom/client'
import { Toaster } from 'sonner'
import './index.css'
import App from './App.tsx'
import { LanguageProvider } from './contexts/LanguageContext'

createRoot(document.getElementById('root')!).render(
  <LanguageProvider>
    <App />
    <Toaster position="top-center" richColors closeButton />
  </LanguageProvider>,
)
