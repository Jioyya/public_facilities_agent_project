import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { copyFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

// maplibre-gl v6 的 worker 是独立文件且构建器不会自动搬运：复制进 public/ 并在
// 入口用 setWorkerUrl('/maplibre-gl-worker.mjs') 指向（dev/build 双形态均可服务）
function copyMaplibreWorker() {
  return {
    name: 'copy-maplibre-worker',
    buildStart() {
      const src = resolve(__dirname, 'node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs')
      const destDir = resolve(__dirname, 'public')
      mkdirSync(destDir, { recursive: true })
      copyFileSync(src, resolve(destDir, 'maplibre-gl-worker.js'))
    },
  }
}

// 开发期 /api 代理到本地 FastAPI；生产由 FastAPI StaticFiles 直接服务 dist
export default defineConfig({
  plugins: [vue(), copyMaplibreWorker()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8600',
        changeOrigin: true,
      },
    },
  },
})
