import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// The build lands inside the Python package so `vpswatch serve` ships the UI.
export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: fileURLToPath(new URL('../src/vpswatch/web/dist', import.meta.url)),
    emptyOutDir: true,
    assetsInlineLimit: 0, // CSP: no data: fonts or scripts
  },
  server: { proxy: { '/api': 'http://127.0.0.1:18080', '/healthz': 'http://127.0.0.1:18080' } },
})
