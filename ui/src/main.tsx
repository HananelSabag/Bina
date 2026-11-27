import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/rubik'
import '@fontsource/frank-ruhl-libre/400.css'
import '@fontsource/frank-ruhl-libre/500.css'
import '@fontsource/frank-ruhl-libre/700.css'
import './styles.css'
import './bina-theme.css'
import { isNativeApp, takePairingFromUrl } from './api'
import App from './App'

takePairingFromUrl() // #pair=<token> in the address bar pairs this device once
window.addEventListener("hashchange", () => { if (location.hash.startsWith("#code=")) location.reload() })

// Offline app shell for the installed PWA (only on a secure origin: https or localhost).
if ('serviceWorker' in navigator && import.meta.env.PROD && window.isSecureContext && !isNativeApp) {
  void navigator.serviceWorker.register('/sw.js')
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
