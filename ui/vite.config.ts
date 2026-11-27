import { existsSync } from 'node:fs'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// `npm run dev` serves the UI on :5173 and forwards the API and the WebSocket to the core on :8420.
// `npm run build` writes ui/dist, which the core serves itself (one origin, one port).
export default defineConfig({
  plugins: [react()],
  // push needs the user's own Firebase config in the APK; without it, the app never registers
  // (Firebase isn't there to answer, and Android would end the app): see core/bina/push.py
  define: { __PUSH__: JSON.stringify(existsSync('android/app/google-services.json')) },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8420',
      '/ws': { target: 'ws://127.0.0.1:8420', ws: true },
    },
  },
  build: { chunkSizeWarningLimit: 900 },
})
