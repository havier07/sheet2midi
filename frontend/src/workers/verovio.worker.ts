import wasmUrl from 'verovio/wasm?url'
import { VerovioToolkit } from 'verovio/esm'

const ready = (async () => {
  // The distributed Emscripten module also has a Node branch. Load it intact.
  const url = import.meta.env.DEV ? '/verovio-runtime.mjs' : wasmUrl
  const factory: typeof import('verovio/wasm') = await import(/* @vite-ignore */ url)
  const module = await factory.default()
  const toolkit = new VerovioToolkit(module)
  module.cwrap('enableLogToBuffer', null, ['number'])(1)
  return toolkit
})()
const cache = new Map<number,string>()
let revision = 0
let source = ''
type Request = { revision: number; page: number } |
  { revision: number; mei: string; width: number; height: number; measures: string[]; original?:boolean }

self.onmessage = async ({data}: MessageEvent<Request>) => {
  try {
    const tk = await ready
    if ('mei' in data) {
      revision = data.revision
      cache.clear()
      tk.setOptions({pageWidth:data.width, pageHeight:data.height, pageMarginTop:40,
        pageMarginLeft:60,pageMarginRight:60,pageMarginBottom:55,
        svgViewBox:true, header:'none', footer:'none', breaks:data.original?'encoded':'auto',
        justifyVertically:false, spacingStaff:9, spacingSystem:13,
        minLastJustification:data.mei.includes('<syl ') ? 0 : .8,
        lyricTopMinMargin:4, lyricHeightFactor:1.35, lyricNoStartHyphen:true})
      if (source !== data.mei) {
        if (!tk.loadData(data.mei)) throw new Error('Verovio không đọc được MEI')
        source = data.mei
      } else tk.redoLayout()
      const count = tk.getPageCount()
      if (!count) throw new Error('Bản nhạc không có trang')
      postMessage({revision, count, pages:data.measures.map(id => tk.getPageWithElement(id))})
    } else if (revision === data.revision) {
      const {page} = data
      const svg = cache.get(page) ?? tk.renderToSVG(page,false)
      if (!/<svg[^>]+viewBox="0 0 [1-9]/.test(svg)) throw new Error('SVG không hợp lệ')
      cache.delete(page)
      cache.set(page,svg)
      if (cache.size > 7) cache.delete(cache.keys().next().value!)
      postMessage({revision, page, svg})
    }
  } catch (err) { postMessage({revision:data.revision, error:String(err)}) }
}
