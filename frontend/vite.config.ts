import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { createReadStream } from 'node:fs'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [react(), {
    name: 'verovio-static-module',
    configureServer(server) {
      // Bypass dev JS transforms for the precompiled 8 MB Emscripten module.
      const file = fileURLToPath(new URL('./node_modules/verovio/dist/verovio-module.mjs',import.meta.url))
      server.middlewares.use('/verovio-runtime.mjs', (_req, res) => {
        res.setHeader('Content-Type','text/javascript')
        createReadStream(file).on('error', () => { res.statusCode=500; res.end() }).pipe(res)
      })
    },
  }],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  optimizeDeps: { exclude: ['verovio'] },
})
