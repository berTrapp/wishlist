import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/tokens.css'
import './styles/app.css'
import App from './App.tsx'
import { stashCapturedFromUrl } from './lib/bookmarklet'

// Produto enviado pelo botão "Salvar na WishList": guarda antes do login para não se perder
stashCapturedFromUrl()

// App instalável e com abertura sem internet (só no site publicado; no dev o cache atrapalha)
if (import.meta.env.PROD && import.meta.env.VITE_ROUTER !== 'memory' && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}))
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
