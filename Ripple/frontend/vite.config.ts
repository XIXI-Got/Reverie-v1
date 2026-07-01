import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Scheme B: Proxy to api.py (new standard REST API on port 1314)
      // All /api/* now expect { success, data, error } wrapper
      '/api': {
        target: 'http://localhost:1314',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://localhost:1314',
        changeOrigin: true,
      },
      // Auth on api.py (same port as REST API)
      '/api/auth': {
        target: 'http://localhost:1314',
        changeOrigin: true,
      },
      // Legacy server.py routes (hooks, dashboard HTML)
      '/auth': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/breath-hook': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/dream-hook': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/ingest': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/dashboard': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
