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
      .then(blob=>{if(!controller.signal.aborted) setUrl(src=URL.createObjectURL(blob))})
      .catch(()=>{if(!controller.signal.aborted) setError(true)})
    return ()=>{controller.abort();if(src) URL.revokeObjectURL(src)}
  },[base,file,apiKey])
  const [x,y,right,bottom]=region?.source_bbox??[0,0,1,1]
  const [zoom,setZoom]=useState<number>()
  const [overlay,toggle]=useState(true)
  const drag=useRef({x:0,y:0})
  const scale=zoom??clamp(.85/(right-x),1.15,6)
  useLayoutEffect(()=>{
    const el=view.current
    const image=el?.querySelector('img')
    if(!el || !image) return
    const center=()=>{
      if(zoom===0 && image.naturalHeight) {
        image.parentElement!.style.width=Math.min(el.clientWidth,el.clientHeight*image.naturalWidth/image.naturalHeight)+'px'
      }
      const w=image.clientWidth,h=image.clientHeight
      if(!w || !h) return
      el.scrollTo({left:(x+right)/2*w-el.clientWidth/2,top:(y+bottom)/2*h-el.clientHeight/2,
        behavior:minimalMotion()?'instant':'smooth'})
    }
    const observer=new ResizeObserver(center)
    observer.observe(image)
    observer.observe(el)
    center()
    return ()=>observer.disconnect()
  },[url,x,y,right,bottom,zoom])
  if(!region) return null
  function magnify(factor:number) {
    const el=view.current
    if(el) setZoom(clamp((el.querySelector('img')?.clientWidth??el.clientWidth)/el.clientWidth*factor,.25,12))
  }
  return <section className="sourcePane" aria-label="Ảnh nguồn">
    <div className="sourceTools">
      <span>Ảnh nguồn{region.approximate && ' · ước tính'}</span>
      <button title="Thu nhỏ ảnh" onClick={()=>magnify(.8)}><Minus/></button>
      <button title="Phóng to ảnh" onClick={()=>magnify(1.25)}><Plus/></button>
      <button aria-pressed={zoom===0} onClick={()=>setZoom(zoom===0?undefined:0)}>Vừa khít</button>
      <ToggleSwitch label="Lớp phủ đối chiếu" checked={overlay} change={toggle}/>
    </div>
    <div className="sourceScroll" ref={view} onPointerDown={e=>{
      if(!e.isPrimary || e.button!==0) return
      const el=e.currentTarget
      el.setPointerCapture(e.pointerId)
      drag.current={x:e.clientX+el.scrollLeft,y:e.clientY+el.scrollTop}
    }} onPointerMove={e=>{
      const el=e.currentTarget
      if(el.hasPointerCapture(e.pointerId)) el.scrollTo(drag.current.x-e.clientX,drag.current.y-e.clientY)
    }}>
      {error?'Không mở được ảnh nguồn.':!url?'Đang tải ảnh…':
        <div className="sourcePage" style={{width:zoom===0?'100%':scale*100+'%'}}>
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
