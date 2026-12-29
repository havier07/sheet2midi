import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { createReadStream } from 'node:fs'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [react(), {
    name: 'static-music-modules',
    configureServer(server) {
      // Vite dev rejects JS imports from public. Serve only the known modules
      // unchanged, including alphaTab's relative worker and AudioWorklet URLs.
      function serve(path:string,source:string) {
        const file = fileURLToPath(new URL(source,import.meta.url))
        server.middlewares.use(path, (_req, res) => {
          res.setHeader('Content-Type','text/javascript')
          createReadStream(file).on('error', () => { res.statusCode=500; res.end() }).pipe(res)
        })
      }
      serve('/verovio-runtime.mjs','./node_modules/verovio/dist/verovio-module.mjs')
      for (const suffix of ['', '.core', '.worker', '.worklet']) {
        const path='/alphatab/alphaTab'+suffix+'.min.mjs'
        serve(path,'./public'+path)
      }
    },
  }],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  optimizeDeps: { exclude: ['verovio'] },
})
