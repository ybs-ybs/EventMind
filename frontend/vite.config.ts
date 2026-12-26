import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

const root = fileURLToPath(new URL('.', import.meta.url))
export default defineConfig(({ mode, command }) => {
  const env = loadEnv(mode, root, 'API_PROXY_TARGET')
  const target = env.API_PROXY_TARGET || 'http://127.0.0.1:8000'
  return {
    plugins: [react()],
    // The standalone console can have its own node_modules. Use the portal's React for the shared entry.
    resolve: { alias: { '@': root }, dedupe: ['react', 'react-dom', 'lucide-react'] },
    server: { proxy: { '^/api/v1(?:/|$)': { target, changeOrigin: true } } },
    // public 目前仅包含 MSW 脚本。发布包不复制该文件。
    publicDir: command === 'build' ? false : 'public',
    define: command === 'build' ? { 'import.meta.env.VITE_USE_MOCK': '"false"' } : {},
    test: { environment: 'jsdom', setupFiles: ['./test/setup.ts'] },
  }
})
