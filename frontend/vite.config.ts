import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { createReadStream, readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

let origin = ''

export default defineConfig({
  plugins: [react(), {
    name: 'site-metadata',
    configResolved(config) {
      const value = loadEnv(config.mode, config.envDir).VITE_SITE_URL
      if (!value) return
      const url = new URL(value)
      if (!['https:', 'http:'].includes(url.protocol) || url.pathname !== '/')
        throw new Error('VITE_SITE_URL phải là địa chỉ gốc của website')
      origin = url.origin
    },
    transformIndexHtml(html) {
      if (!origin) return html
      return html.replaceAll('"/og-preview.png"', '"' + origin + '/og-preview.png"')
        .replace('"@type": "WebApplication",', '"@type": "WebApplication", "url": "' + origin + '/",')
        .replace('</head>', `<link rel="canonical" href="${origin}/" /><meta property="og:url" content="${origin}/" /></head>`)
    },
    writeBundle(options) {
      if (!origin || !options.dir) return
      for (const file of ['robots.txt', 'sitemap.xml']) {
        const path = resolve(options.dir, file)
        writeFileSync(path, readFileSync(path,'utf8').replaceAll('http://localhost:5173', origin))
      }
    },
  }, {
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
