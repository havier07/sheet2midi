import { minimalMotion } from '../motion'
import { memo, useLayoutEffect, useEffect, useRef, useState } from 'react'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import { clamp, upper, type Score } from '../player/score'
import { rtl } from './KaraokeBar'

interface Props {
  score: Score
  title: string
  composer?: string
  zoom: number
  clock: AudioClockMaster
  seek: (ms: number) => void
  selection?:string
  edit?:(id:string,extend:boolean)=>void
  range?:string[]
  original?:boolean
  dragPitch?:(id:string,delta:number,commit:boolean)=>void
  report: (message: string) => void
  pageChange: (value: string) => void
  pageSvg?: (svg:string|undefined) => void
}
interface Layout { count: number; width: number; height: number; revision: number }
type WorkerReply = {revision: number; error?: string; count: number; pages: number[]; page: number; svg: string}

// One sandbox, one WASM runtime. Never reuse a message revision across scores.
let sharedWorker: Worker | undefined
let generation = 0
if (import.meta.hot) import.meta.hot.dispose(() => sharedWorker?.terminate())

function fitLyrics(page: HTMLDivElement) {
  const rows = new Map<string,SVGTextElement[]>()
  for (const text of page.querySelectorAll<SVGTextElement>('g.syl text')) {
    const row = text.getAttribute('y')!
    if (!rows.has(row)) rows.set(row,[])
    rows.get(row)!.push(text)
    if (rtl(text.textContent ?? '')) text.setAttribute('direction','rtl')
  }
  const x = (t: SVGTextElement) => Number(t.getAttribute('x'))
  const right = page.querySelector('svg')!.viewBox.baseVal.width * 10 - 1200
  for (const row of rows.values()) {
    row.sort((a,b) => x(a)-x(b))
    const sizes = row.map(t => t.getComputedTextLength())
    row.forEach((text,i) => {
      const available = Math.max(280,(row[i+1] ? x(row[i+1]) : right) - x(text) - 110)
      const leaf = text.querySelector('tspan[font-size]')
      if (!leaf || sizes[i] <= available) return
      // The bundled SMuFL metrics do not measure all Noto scripts. Fit narrow
      // collisions and wrap long runs without splitting a grapheme or changing IDs.
      const graphemes = [...new Intl.Segmenter(undefined,{granularity:'grapheme'})
        .segment(leaf.textContent ?? '')].map(g=>g.segment)
      const lines = Math.ceil(sizes[i]/(available*1.35))
      const n = Math.max(1,Math.ceil(graphemes.length/lines))
      if (lines > 1) {
        leaf.textContent = ''
        for (let k=0;k<graphemes.length;k+=n) {
          const line = document.createElementNS('http://www.w3.org/2000/svg','tspan')
          line.setAttribute('x',String(x(text)))
          line.setAttribute('dy',k ? '1.3em':'0')
          line.textContent = graphemes.slice(k,k+n).join('')
          leaf.append(line)
        }
      }
      for (const part of lines > 1 ? leaf.children : [leaf]) {
        part.setAttribute('lengthAdjust','spacingAndGlyphs')
        part.setAttribute('textLength',String(Math.min(available, sizes[i]/lines)))
      }
    })
  }
}

const Page = memo(function Page({svg}: {svg: string}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(()=>{
    const page = ref.current!
    if (!page.querySelector('g.syl')) return
    // Request actual fallback fonts before measuring SVG text.
    page.getBoundingClientRect()
    let alive = true
    void document.fonts.ready.then(()=>{if (alive) fitLyrics(page)})
    return ()=>{alive=false}
  },[svg])
  return <div ref={ref} className="engraving" dangerouslySetInnerHTML={{__html:svg}} />
})

export default function CleanSheetView({score, title, composer, zoom, clock, seek, report, pageChange, pageSvg, edit, selection,range,original,dragPitch}: Props) {
  const [printedTempo,setPrintedTempo]=useState(false)
  const drag=useRef<{id:string;y:number;delta:number;pointer:number}|undefined>(undefined)
  const suppress=useRef(false)
  const root = useRef<HTMLDivElement>(null)
  const [layout,setLayout] = useState<Layout>()
  const [center,setCenter] = useState(1)
  const [svgs,setSvgs] = useState(new Map<number,string>())
  const worker = useRef<Worker>(null)
  const pages = useRef(new Map<string,number>())
  const target = useRef<string | undefined>(undefined)
  const painted = useRef(new Set<string>())
  const pending = useRef(new Set<number>())
  const windowPage = useRef(1)
  const revision = useRef(0)
  const seekingPage=useRef(false)
  const selected=useRef(selection)
  selected.current=selection
  const followed = useRef('')

  // SVG is vector. Scale the current page immediately, then let the browser
  // repaint at the final CSS width without rebuilding Verovio's page map.
  const [rendered,commitZoom]=useState({width:zoom})
  const widthZoom=rendered.width
  const previewing=useRef(false)
  const anchor=useRef<{el:Element;x:number;y:number}|undefined>(undefined)
  useLayoutEffect(()=>{
    const view=root.current!, pages=view.querySelector<HTMLElement>('.pages')!
    const bounds=view.getBoundingClientRect()
    const mid=(el:Element)=>{
      const r=el.getBoundingClientRect()
      return {el,x:r.left+r.width/2,y:r.top+r.height/2}
    }
    if(zoom===widthZoom && !previewing.current) {
      pages.style.transition='none'
      pages.style.transform=''
      if(anchor.current) {
        const {el,x,y}=anchor.current
        anchor.current=undefined
        if(el.isConnected) {
          const after=mid(el)
          view.scrollBy({left:after.x-x,top:after.y-y,behavior:'instant'})
        }
      }
      return
    }
    if(!anchor.current) {
      view.scrollTo({top:view.scrollTop,left:view.scrollLeft,behavior:'instant'})
      const id=selection||clock.focus
      const focus=id && document.getElementById(id)
      const measure=focus && (focus.closest('.measure')??focus)
      const visible=(r:DOMRect)=>r.bottom>=bounds.top && r.top<=bounds.bottom && r.right>=bounds.left && r.left<=bounds.right
      if(measure && visible(measure.getBoundingClientRect())) anchor.current=mid(measure)
      else {
        let best=Infinity
        for(const el of view.querySelectorAll('.measure')) {
          if(!visible(el.getBoundingClientRect())) continue
          const point=mid(el)
          const dist=Math.hypot(point.x-bounds.left-bounds.width/2,point.y-bounds.top-bounds.height/2)
          if(dist<best) {anchor.current=point;best=dist}
        }
      }
      anchor.current??=mid(view.querySelector('[data-page="'+windowPage.current+'"]')??pages)
    }
    const {x,y}=anchor.current
    const k=zoom/widthZoom
    const left=pages.offsetWidth<view.clientWidth?(view.clientWidth-pages.offsetWidth)/2:0
    const vx=x-bounds.left,vy=y-bounds.top
    // Match the actual scroll limits when zooming back out to a centered page.
    const extra=view.clientWidth*(zoom/100-1)
    const desired=(vx+view.scrollLeft-left)*k-vx
    const scroll=extra<0 ? extra/2 : clamp(desired,0,extra)
    const tx=view.scrollLeft-left-scroll
    const ty=Math.min(view.scrollTop,(vy+view.scrollTop)*(1-k))
    function finish() {
      previewing.current=false
      commitZoom({width:zoom})
    }
    if(minimalMotion()) {finish();return}
    previewing.current=true
    pages.style.transformOrigin='0 0'
    pages.style.transition='transform 180ms cubic-bezier(0.22, 1, 0.36, 1)'
    pages.style.transform='translate3d('+tx+'px,'+ty+'px,0) scale('+k+')'
    const timer=setTimeout(finish,220)
    return ()=>clearTimeout(timer)
  },[zoom,rendered,clock,selection])

  // Export pristine Verovio output, before the playback highlights touch the DOM.
  useEffect(()=>{pageSvg?.(svgs.get(center))},[center,svgs,pageSvg])

  useEffect(() => {
    const view = root.current!
    const doc = new DOMParser().parseFromString(score.mei, 'application/xml')
    const measures = [...doc.querySelectorAll('measure')]
    const bpm=Math.round(score.timing.tempos[0].bpm)
    setPrintedTempo(!!measures[0] && [...measures[0].querySelectorAll('tempo')].some(t=>
      t.getAttribute('visible')!=='false' && (t.hasAttribute('mm') || !!t.textContent?.trim()) &&
      Math.round(Number(t.getAttribute('midi.bpm')??t.getAttribute('mm')))===bpm))
    const ids = measures.map(m => m.getAttribute('xml:id')!)
    const staves = doc.querySelectorAll('scoreDef:first-of-type staffDef').length
    const w = worker.current = sharedWorker ??= new Worker(new URL('../workers/verovio.worker.ts',import.meta.url), {type:'module'})
    w.onerror = () => { sharedWorker = undefined; w.terminate(); report('Không thể nạp Verovio WASM') }
    w.onmessage = ({data}: MessageEvent<WorkerReply>) => {
      if (data.revision !== revision.current) return
      if (data.error) { report(data.error); return }
      if (data.count) {
        const map = pages.current
        map.clear()
        measures.forEach((m,i) => m.querySelectorAll('note,syl,rest,mRest').forEach(el => {
          map.set(el.getAttribute('xml:id')!,data.pages[i] || 1)
        }))
        const focus=selected.current || (clock.time>0 && clock.focus)
        const destination=focus && map.get(focus)
        seekingPage.current=!!selected.current && !!destination
        const current = destination || Math.min(windowPage.current,data.count)
        target.current = !selected.current && destination ? clock.focus : undefined
        windowPage.current = current
        pending.current.clear()
        setCenter(current)
        setSvgs(new Map())
        setLayout({count:data.count,width,height,revision:data.revision})
      } else {
        pending.current.delete(data.page)
        if (Math.abs(windowPage.current-data.page) > 1) return
        setSvgs(prev => new Map(prev).set(data.page,data.svg))
        report('')
      }
    }
    let width = 0, height = 0, timer = 0
    const paginate = () => {
      const next = clamp(Math.round(view.clientWidth * 1.78), score.sync.lyrics.length ? 1750 : 850, 2500)
      if (next === width) return
      width = next
      height = Math.max(1900, Math.round(width * 1.31), staves * 265 + 260)
      revision.current = ++generation
      w.postMessage({revision:revision.current,mei:score.mei,measures:ids,width,height,
        original:original && !!doc.querySelector('sb,pb:not(:first-child)')})
    }
    const resize = new ResizeObserver(() => {
      clearTimeout(timer)
      timer = window.setTimeout(paginate,180)
    })
    resize.observe(view)
    if(!selected.current) view.scrollTop = 0
    if(!view.querySelector('.engraving')) report('Đang nạp Verovio WASM và dàn trang…')
    paginate()
    return () => { resize.disconnect(); clearTimeout(timer); w.onmessage = null; w.onerror = null }
  }, [score,clock,report,original])

  useEffect(()=>{
    if(!range?.length) return
    const marked=range.map(id=>document.getElementById(id))
    marked.forEach(el=>el?.classList.add('edit-range'))
    return ()=>marked.forEach(el=>el?.classList.remove('edit-range'))
  },[range,svgs])

  useEffect(() => {
    if (!layout) return
    const view = root.current!
    const observer = new IntersectionObserver(entries => {
      if (target.current || seekingPage.current || anchor.current) return
      for (const e of entries) if (e.isIntersecting) {
        const p = Number((e.target as HTMLElement).dataset.page)
        windowPage.current = p
        setCenter(p)
      }
    },{root:view, rootMargin:`-${Math.floor(view.clientHeight*.32)}px 0px -${Math.floor(view.clientHeight*.66)}px 0px`})
    view.querySelectorAll('[data-page]').forEach(p => observer.observe(p))
    return () => observer.disconnect()
  },[layout])

  useEffect(() => {
    if (!layout) return
    pageChange(center + ' / ' + layout.count)
    setSvgs(prev => {
      if (![...prev.keys()].some(k => Math.abs(center-k)>1)) return prev
      return new Map([...prev].filter(([k]) => Math.abs(center-k)<=1))
    })
    for (const page of [center,center+1,center-1]) {
      if (page < 1 || page > layout.count || svgs.has(page) || pending.current.has(page)) continue
      pending.current.add(page)
      worker.current!.postMessage({revision:layout.revision,page})
    }
  },[layout,center,svgs,pageChange])

  useEffect(() => {
    const view = root.current!
    const sync = score.sync
    const find = (id: string) => document.getElementById(id)
    const mark = (id: string, cls: string) => find(id)?.classList.add(cls)
    sync.rhythm_warning?.forEach(id => mark(id,'rhythm-warning'))
    sync.text_warning?.forEach(id => mark(id,'text-warning'))
    for (const warning of sync.warnings) {
      const [type,id] = warning.split(':')
      if (id && type === 'rhythm_warning') mark(id.trim(),'rhythm-warning')
      if (id && type === 'text_warning') mark(id.trim(),'text-warning')
    }
    sync.lyrics.forEach(l => {
      if (l.text_warning) mark(l.mei_syl_id,'text-warning')
    })
    function highlight(follow = true) {
      for (const id of painted.current) if (!clock.counts.has(id)) find(id)?.classList.remove('active')
      painted.current.clear()
      for (const [id,color] of clock.colors) {
        const el = find(id)
        if (!el) continue
        el.style.setProperty('--track',color)
        el.classList.add('active')
        painted.current.add(id)
      }
      if(selected.current || anchor.current) return
      const id = target.current ?? (follow ? clock.focus : undefined)
      if (!id || !layout) return
      const page = pages.current.get(id)
      if (!page) return
      if (Math.abs(windowPage.current - page) > 1 || !svgs.has(page)) {
        target.current = id
        windowPage.current = page
        setCenter(page)
        return
      }
      target.current = undefined
      const note = find(id)
      if (!note) return
      const bounds = view.getBoundingClientRect()
      const box = (note.closest('.staff') ?? note).getBoundingClientRect()
      if (view.scrollWidth > view.clientWidth) {
        const head = note.getBoundingClientRect()
        if (head.left < bounds.left || head.right > bounds.right)
          view.scrollLeft += head.left - bounds.left - view.clientWidth*.3
      }
      const y = box.top - bounds.top
      if (y < 0 || y + box.height > view.clientHeight - 16) {
        const top = view.scrollTop + y - view.clientHeight * .28
        view.scrollTo({top, behavior:minimalMotion() || Math.abs(top-view.scrollTop)>view.clientHeight ? 'instant':'smooth'})
      }
    }
    highlight(false)
    return clock.subscribe(highlight)
  },[layout,svgs,clock,score])

  useEffect(()=>{
    if(!selection || !layout || layout.revision!==revision.current) return
    const page=pages.current.get(selection)
    if(!page) return
    const key=layout.revision+'/'+selection
    if(!svgs.has(page)) {
      if(followed.current===key) return
      seekingPage.current=true
      windowPage.current=page
      setCenter(page)
      return
    }
    const el=root.current!.querySelector('#'+CSS.escape(selection))
    if(!el) {seekingPage.current=false;return}
    el.classList.add('edit-selected')
    const view=root.current!
    const bounds=view.getBoundingClientRect()
    const box=(el.querySelector('.notehead')??el).getBoundingClientRect()
    if(followed.current!==key) {
      seekingPage.current=true
      windowPage.current=page
      setCenter(page)
      view.scrollBy({top:box.top+box.height/2-bounds.top-view.clientHeight/2,
        left:box.left+box.width/2-bounds.left-view.clientWidth/2,
        behavior:minimalMotion()?'instant':'smooth'})
    }
    followed.current=key
    const done=()=>{seekingPage.current=false}
    const fallback=setTimeout(done,1000)
    view.addEventListener('scrollend',done)
    view.addEventListener('wheel',done)
    return ()=>{
      clearTimeout(fallback)
      view.removeEventListener('scrollend',done)
      view.removeEventListener('wheel',done)
      el.classList.remove('edit-selected')
    }
  },[selection,layout,svgs])

  const bpm = Math.round(score.timing.tempos[0].bpm)
  const study = score.id === 'study'
  return <div className="viewport" ref={root}
    onPointerDown={event=>{
      suppress.current=false
      if(!dragPitch || event.button!==0 || event.shiftKey) return
      const el=(event.target as Element).closest('g.note')
      if(el && !(event.target as Element).closest('g.syl'))
        drag.current={id:el.id,y:event.clientY,delta:0,pointer:event.pointerId}
    }}
    onPointerMove={event=>{
      const d=drag.current
      if(!d || event.pointerId!==d.pointer || !(event.buttons&1)) return
      const delta=Math.round((d.y-event.clientY)/9)
      if(delta===d.delta) return
      if(!suppress.current) event.currentTarget.setPointerCapture(d.pointer)
      suppress.current=true
      d.delta=delta
      dragPitch?.(d.id,delta,false)
    }}
    onPointerCancel={()=>{drag.current=undefined}}
    onPointerUp={event=>{
      const d=drag.current
      if(d && d.pointer===event.pointerId && suppress.current) dragPitch?.(d.id,d.delta,true)
      drag.current=undefined
    }}
    onClick={event => {
    if(edit) {
      if(suppress.current) return
      const el=(event.target as Element).closest('g.syl,g.note,g.rest,g.mRest,g.measure')
      if(el) edit(el.id,event.shiftKey)
      return
    }
    const note = (event.target as Element).closest('g.note')
    if (!note) return
    const times = clock.positions.get(note.id)
    if (times?.length) seek(times[Math.max(0,upper(times,clock.time,t=>t)-1)])
  }}>
    <div className="pages" style={{width:widthZoom+'%'}}>
      {Array.from({length:layout?.count ?? 1}, (_,i) => {
        const svg = Math.abs(center-i-1)<=1 && svgs.get(i+1)
        return <article key={i} data-page={i+1} className="paper">
          {!i && <div className="scoreHeading">
            <h1>{title}</h1>
            <div><b>{study && 'Andante '}{!printedTempo && '(♩ = '+bpm+')'}</b>
              <i>{composer || (study ? 'Piano solo' : score.meta.stems.length + ' bè')}</i></div>
          </div>}
          <div style={{aspectRatio:layout ? layout.width+'/'+layout.height : '1/1.31'}}>
            {svg ? <Page svg={svg}/> : <div className="skeleton"/>}
          </div>
          <div className="folio">{i+1}</div>
        </article>
      })}
    </div>
  </div>
}
