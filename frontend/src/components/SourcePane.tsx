import {useEffect,useLayoutEffect,useRef,useState} from 'react'
import {Minus,Plus} from 'lucide-react'
import {clamp,type SourceRegion} from '../player/score'
import {ToggleSwitch} from './ToggleSwitch'
import {minimalMotion} from '../motion'

export function Preview({base,apiKey,region}:{base:string;apiKey:string;region?:SourceRegion}) {
  const view=useRef<HTMLDivElement>(null)
  const [url,setUrl]=useState('')
  const [error,setError]=useState(false)
  const file=region?.preview
  useEffect(()=>{
    setUrl('')
    setError(false)
    if(!file) return
    const controller=new AbortController()
    let src=''
    fetch(base+encodeURIComponent(file),{signal:controller.signal,headers:apiKey?{'X-API-Key':apiKey}:{}})
      .then(r=>{if(!r.ok) throw Error(); return r.blob()})
      .then(async blob=>{
        if(controller.signal.aborted) return
        // Decode before mounting. Otherwise the first frame can measure the
        // alt-text placeholder and then pan to the decoded image during zoom.
        const img=new Image()
        img.src=src=URL.createObjectURL(blob)
        await img.decode()
        if(!controller.signal.aborted) setUrl(src)
      })
      .catch(()=>{if(!controller.signal.aborted) setError(true)})
    return ()=>{controller.abort();if(src) URL.revokeObjectURL(src)}
  },[base,file,apiKey])
  const [x,y,right,bottom]=region?.source_bbox??[0,0,1,1]
  const [fit,setFit]=useState(false)
  const [overlay,toggle]=useState(true)
  const manual=useRef<number|undefined>(undefined)
  const magnify=useRef<(factor:number)=>void>(()=>{})
  const reset=useRef<()=>void>(()=>{})
  const transform=useRef({x:0,y:0,k:1})
  useLayoutEffect(()=>{
    const el=view.current
    const page=el?.querySelector<HTMLElement>('.sourcePage')
    if(!el || !page) return
    let frame=0, ready=false, w=0, h=0, cx=0, cy=0
    let target=transform.current, start=target, started=0, lastPaint=0
    function render(now:number) {
      lastPaint=now
      const elapsed=clamp((now-started)/200,0,1)
      // Use one time-based easing for scale and translation to keep the pivot fixed.
      const t=minimalMotion() || elapsed===1 ? 1 : -Math.expm1(-5*elapsed)/-Math.expm1(-5)
      const {x,y,k}=transform.current=t===1?target:{
        x:start.x+t*(target.x-start.x),y:start.y+t*(target.y-start.y),k:start.k+t*(target.k-start.k)
      }
      page!.style.transform='translate3d('+x+'px,'+y+'px,0) scale('+k+')'
      frame=t===1?0:requestAnimationFrame(render)
    }
    function aim(next:typeof target,instant=false) {
      start=transform.current
      target=next
      // Repeated wheel samples before a paint share the first sample's timestamp.
      if(!frame || started<lastPaint) started=performance.now()
      if(instant || minimalMotion()) {
        cancelAnimationFrame(frame)
        render(started+201)
      } else if(!frame) frame=requestAnimationFrame(render)
    }
    function center() {
      // offsetWidth rounds to whole CSS pixels, which moves the spotlight at high zoom.
      const css=getComputedStyle(page!)
      w=parseFloat(css.width);h=parseFloat(css.height)
      if(!(w>0 && h>0) || !page!.querySelector("img")?.naturalHeight) return
      cx=(x+right)*w/2;cy=(y+bottom)*h/2
      const box=page!.querySelector<HTMLElement>('.sourceBox')
      if(box) {
        const rect=getComputedStyle(box)
        cx=parseFloat(rect.left)+parseFloat(rect.width)/2
        cy=parseFloat(rect.top)+parseFloat(rect.height)/2
      }
      const fit=manual.current===0
      const k=fit?Math.min(1,el!.clientHeight/h):manual.current??clamp(.85/(right-x),1.15,6)
      aim({x:el!.clientWidth/2-(fit?w/2:cx)*k,
        y:el!.clientHeight/2-(fit?h/2:cy)*k,k},!ready)
      page!.style.visibility="visible"
      ready=true
    }
    function zoom(factor:number,px?:number,py?:number) {
      if(!ready) return
      const from=transform.current
      const k=manual.current=clamp(target.k*factor,.25,12)
      setFit(false)
      const ax=px??from.x+cx*from.k
      const ay=py??from.y+cy*from.k
      aim({x:ax+(from.x-ax)*k/from.k,y:ay+(from.y-ay)*k/from.k,k})
    }
    magnify.current=zoom
    reset.current=center
    function wheel(e:WheelEvent) {
      e.preventDefault()
      e.stopPropagation()
      if(e.ctrlKey || e.metaKey || (!e.shiftKey && e.deltaY && !e.deltaX)) {
        const rect=el!.getBoundingClientRect()
        const unit=e.deltaMode===1?16:e.deltaMode===2?rect.height:1
        zoom(Math.exp(clamp(-e.deltaY*unit*.002,-.5,.5)),e.clientX-rect.left,e.clientY-rect.top)
      } else aim({...target,x:target.x-e.deltaX,y:target.y-e.deltaY})
    }
    let drag={x:0,y:0}
    el.onpointerdown=e=>{
      if(!e.isPrimary || e.button!==0) return
      el.setPointerCapture(e.pointerId)
      aim(transform.current,true)
      drag={x:e.clientX-target.x,y:e.clientY-target.y}
    }
    el.onpointermove=e=>{
      if(el.hasPointerCapture(e.pointerId)) aim({...target,x:e.clientX-drag.x,y:e.clientY-drag.y},true)
    }
    el.addEventListener('wheel',wheel,{passive:false})
    const image=page.querySelector('img')!
    const decoded=()=>{if(!ready) center()}
    image.addEventListener('load',decoded)
    const size=()=>[page.offsetWidth,page.offsetHeight,el.clientWidth,el.clientHeight].join('/')
    let dimensions=size()
    const observer=new ResizeObserver(()=>{
      const d=size()
      if(dimensions!==d) center()
      dimensions=d
    })
    observer.observe(page)
    observer.observe(el)
    center()
    return ()=>{
      image.removeEventListener('load',decoded)
      observer.disconnect()
      cancelAnimationFrame(frame)
      el.onpointerdown=el.onpointermove=null
      el.removeEventListener('wheel',wheel)
    }
  },[url,x,y,right,bottom])
  if(!region) return null
  return <section className="sourcePane" aria-label="Ảnh nguồn">
    <div className="sourceTools">
      <span>Ảnh nguồn{region.approximate && ' · ước tính'}</span>
      <button data-tooltip aria-label="Thu nhỏ ảnh" onClick={()=>magnify.current(.8)}><Minus/></button>
      <button data-tooltip aria-label="Phóng to ảnh" onClick={()=>magnify.current(1.25)}><Plus/></button>
      <button aria-pressed={fit} onClick={()=>{
        manual.current=fit?undefined:0;setFit(!fit);reset.current()
      }}>Vừa khít</button>
      <ToggleSwitch label="Lớp phủ đối chiếu" checked={overlay} change={toggle}/>
    </div>
    <div className="sourceScroll" ref={view}>
      {error?'Không mở được ảnh nguồn.':!url?'Đang tải ảnh…':
        <div className="sourcePage">
          <img alt="Ảnh bản nhạc gốc" draggable={false} src={url}/>
          {overlay && <div className="sourceBox" data-estimate={region.approximate} style={{left:100*x+'%',top:100*y+'%',
            width:100*(right-x)+'%',height:100*(bottom-y)+'%'}}/>}
        </div>}
    </div>
  </section>
}

export function Splitter({ratio,resize}:{ratio:number;resize:(value:number)=>void}) {
  const [stacked,stack]=useState(()=>matchMedia('(max-width:760px)').matches)
  useEffect(()=>{
    const media=matchMedia('(max-width:760px)')
    const update=()=>stack(media.matches)
    media.addEventListener('change',update)
    return ()=>media.removeEventListener('change',update)
  },[])
  return <div role="separator" tabIndex={0} className="splitter" aria-label="Tỷ lệ ảnh nguồn"
    aria-valuenow={Math.round(ratio)} aria-valuemin={20} aria-valuemax={80}
    aria-orientation={stacked?'horizontal':'vertical'}
    onPointerDown={e=>e.currentTarget.setPointerCapture(e.pointerId)}
    onPointerMove={e=>{
      if(!e.currentTarget.hasPointerCapture(e.pointerId)) return
      const rect=e.currentTarget.parentElement!.getBoundingClientRect()
      resize(clamp(100*(stacked?(e.clientY-rect.top)/rect.height:(e.clientX-rect.left)/rect.width),20,80))
    }}
    onDoubleClick={()=>resize(45)}
    onKeyDown={e=>{
      if(!['ArrowUp','ArrowLeft','ArrowDown','ArrowRight'].includes(e.key)) return
      e.preventDefault()
      resize(clamp(ratio+(['ArrowUp','ArrowLeft'].includes(e.key)?-3:3),20,80))
    }}/>
}
