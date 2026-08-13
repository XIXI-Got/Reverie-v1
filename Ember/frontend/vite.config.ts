import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const rootDir = path.dirname(fileURLToPath(import.meta.url))

// Daily entry: http://localhost:1314 (HMR). API runs on :1315 and is proxied.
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
    proxy: {
      '/api': {
        // 127.0.0.1 avoids Windows localhost → ::1 when API binds IPv4 only
        target: 'http://127.0.0.1:1315',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://127.0.0.1:1315',
        changeOrigin: true,
      },
      '/api/auth': {
        target: 'http://127.0.0.1:1315',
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
