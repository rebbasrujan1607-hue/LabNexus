import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath } from 'node:url'

const frontendRoot = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The isolated server does not load project environment files or expose
  // application environment variables to the browser.
  envDir: false,
  envPrefix: [],
  server: {
    host: '127.0.0.1',
    port: 5174,
    strictPort: true,
    fs: { allow: [frontendRoot], deny: ['.env', '.env.*', '*.{crt,pem,key,db,sqlite,sqlite3,log}', '**/.git/**', '**/.labnexus*'] },
    proxy: { '/api': { target: 'http://127.0.0.1:18000', changeOrigin: true } },
  },
})
