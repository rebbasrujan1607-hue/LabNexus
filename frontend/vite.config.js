import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), 'VITE_'), ...process.env }
  if (env.VITE_CLOUD_MODE === 'true' && (env.VITE_PUBLIC_DEMO === 'true' ||
      env.VITE_PROTECTED_PREVIEW === 'true' || env.VITE_API_BASE_URL)) {
    throw new Error('Cloud builds require a relative API and no preview flags.')
  }
  return {
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  }
})
