import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const rootDir = path.dirname(fileURLToPath(import.meta.url))
const apiTarget = process.env.EMBER_API_PROXY || 'http://127.0.0.1:1315'

// Daily entry: http://localhost:1314 (HMR). API runs on :1315 and is proxied.
// Memory lab: EMBER_API_PROXY=http://127.0.0.1:1320 npm run dev
export default defineConfig({
  root: rootDir,
  plugins: [react()],
  build: {
    rollupOptions: {
      input: path.resolve(rootDir, 'index.html'),
    },
  },
  server: {
    port: 1314,
    strictPort: true,
    watch: {
      ignored: ['**/node_modules/**', '**/.git/**', '**/dist/**'],
    },
    proxy: {
      '/api': {
        // 127.0.0.1 avoids Windows localhost → ::1 when API binds IPv4 only
        target: apiTarget,
        changeOrigin: true,
        timeout: 300_000,
        proxyTimeout: 300_000,
      },
      '/health': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/api/auth': {
        target: apiTarget,
        changeOrigin: true,
      },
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
  preview: {
    port: 1314,
    strictPort: true,
  },
})
