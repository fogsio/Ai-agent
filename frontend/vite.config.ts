import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The frontend calls the backend through /api. In development Vite proxies that path.
// VITE_DEV_ALLOWED_HOSTS is an optional comma-separated list for a specific preview/proxy hostname.
// It is read from the environment per process so no shared host is permanently trusted.
const allowedHosts = (process.env.VITE_DEV_ALLOWED_HOSTS || '')
  .split(',')
  .map((host) => host.trim())
  .filter(Boolean)

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    allowedHosts: allowedHosts.length ? allowedHosts : undefined,
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_ORIGIN || 'http://127.0.0.1:8000',
        changeOrigin: false,
      },
    },
  },
  build: { outDir: 'dist', sourcemap: false },
})
