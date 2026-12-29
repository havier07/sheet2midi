import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { MoveHorizontal, MoveVertical, Minus, Plus, Piano } from 'lucide-react'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import type { SpessaEngine } from '../player/SpessaEngine'
import { clamp, upper } from '../player/score'
import { geometry, jumps, keyboard, render, rollData, ruler, visible, type RollView } from '../player/pianoRoll'

function zoomButtons(axis:string,zoom:number,change:(n:number)=>void) {
  return <div className="rollZoom">
    <button title={'Thu nhỏ '+axis} disabled={zoom<=1} onClick={()=>change(zoom/2)}><Minus/></button>
    <button title={'Đặt lại '+axis} onClick={()=>change(1)}>
      {axis==='ngang'?<MoveHorizontal/>:<MoveVertical/>}{zoom}×
    </button>
    <button title={'Phóng to '+axis} disabled={zoom>=8} onClick={()=>change(zoom*2)}><Plus/></button>
  </div>
}

export default function PianoRollCanvas({engine,clock}: {engine:SpessaEngine;clock:AudioClockMaster}) {
  const {score,mix:{muted,solo,transpose}} = engine
  const data = useMemo(()=>rollData(score),[score])
  const marks = useMemo(()=>jumps(score),[score])
  const [zoomX,horizontal] = useState(1)
  const [zoomY,vertical] = useState(1)
  const [height,resize] = useState(()=>clamp(innerHeight*.3,155,335))
  const host = useRef<HTMLDivElement>(null)
  const strip = useRef<HTMLElement>(null)
  const handle = useRef(0)
  const configure = useRef<(patch:Partial<RollView>)=>void>(()=>{})
  const changeHeight = (h:number)=>resize(clamp(h,125,innerHeight*.65))

  useLayoutEffect(()=>{
    const box=host.current!, nav=strip.current!
    const view:RollView={width:box.clientWidth,height:box.clientHeight,dpr:devicePixelRatio,
      zoomX:1,zoomY:1,pan:0,hidden:[],transpose:0}
    let canvas=document.createElement('canvas')
    let worker:Worker | undefined, ctx:CanvasRenderingContext2D | null=null
    let busy=false, pending=false, active=-1, left=0
    let drag:{x:number;y:number;left:number;pan:number;keys:boolean} | undefined
    const paint=()=>{
      const ms=clock.time
      const mark=upper(marks,ms,m=>m.ms)-1
      if (mark!==active) {
        nav.children[active]?.removeAttribute('aria-current')
        active=mark
        const button=nav.children[active] as HTMLElement | undefined
        if (button) {
          button.setAttribute('aria-current','true')
          if (button.offsetLeft<nav.scrollLeft || button.offsetLeft+button.offsetWidth>nav.scrollLeft+nav.clientWidth)
            nav.scrollLeft=button.offsetLeft-8
        }
      }
      if (busy) { pending=true; return }
      left=drag?.left ?? geometry(data,view).leftAt(ms)
      if (worker) {
        busy=true
        worker.postMessage({ms,left})
      } else if (ctx) {
        render(ctx,data,view,{ms,left})
        drawn()
      }
    }
    function drawn() {
      busy=false
      if (pending) { pending=false; paint() }
    }
    function fallback() {
      worker?.terminate()
      worker=undefined
      busy=pending=false
      // A transferred canvas cannot be reclaimed for main-thread drawing.
      canvas=document.createElement('canvas')
      box.replaceChildren(canvas)
      ctx=canvas.getContext('2d',{alpha:false})
      box.dataset.renderer='main'
      paint()
    }
    box.replaceChildren(canvas)
    try {
      if (canvas.transferControlToOffscreen && typeof Worker!=='undefined') {
        const offscreen=canvas.transferControlToOffscreen()
        worker=new Worker(new URL('../workers/pianoRoll.worker.ts',import.meta.url),{type:'module'})
        worker.onmessage=e=>e.data==='drawn' ? drawn() : fallback()
        worker.onerror=e=>{e.preventDefault();fallback()}
        worker.postMessage({canvas:offscreen,data},[offscreen])
        box.dataset.renderer='worker'
      } else fallback()
    } catch { fallback() }
    configure.current=patch=>{
      Object.assign(view,patch)
      worker?.postMessage({view})
      paint()
    }
    const observer=new ResizeObserver(()=>configure.current({
      width:box.clientWidth,height:box.clientHeight,dpr:devicePixelRatio
    }))
    observer.observe(box)
    const unsubscribe=clock.onFrame(paint)
    const pan=(value:number)=>configure.current({pan:clamp(value, -((data.high+data.low)/2),127-(data.high+data.low)/2)})
    function wheel(e:WheelEvent) {
      e.preventDefault()
      pan(view.pan-Math.sign(e.deltaY)*3)
    }
    function scrub(e:PointerEvent,snap:boolean) {
      if (!drag) return
      const {scale,row,y}=geometry(data,view)
      if (drag.keys) { pan(drag.pan+(e.clientY-drag.y)/row); return }
      const x=e.clientX-box.getBoundingClientRect().left
      const py=e.clientY-box.getBoundingClientRect().top
      let time=clamp(drag.left+(x-keyboard)/scale,0,data.duration)
      // A note click targets the same attack as a click in Clean Sheet.
      // Dragging and ruler clicks always address the continuous time axis.
      if (snap && py>=ruler) for (const lane of data.rows) {
        const top=y(lane.pitch+(lane.drum?0:view.transpose))
        if (py<top || py>=top+row) continue
        visible(lane,time,time+.001,n=>{if (!view.hidden.includes(n.channel)) time=n.start_ms})
      }
      engine.seek(time)
    }
    function down(e:PointerEvent) {
      if (!e.isPrimary || e.button!==0) return
      box.setPointerCapture(e.pointerId)
      drag={x:e.clientX,y:e.clientY,left,pan:view.pan,keys:e.clientX-box.getBoundingClientRect().left<keyboard}
      if (!drag.keys) scrub(e,true)
    }
    function move(e:PointerEvent) {
      if (e.isPrimary && drag && (drag.keys || Math.abs(e.clientX-drag.x)>2)) scrub(e,false)
    }
    function end() { drag=undefined; paint() }
    box.onpointerdown=down
    box.onpointermove=move
    box.onlostpointercapture=end
    box.addEventListener('wheel',wheel,{passive:false})
    return ()=>{
      unsubscribe()
      observer.disconnect()
      worker?.terminate()
      box.onpointerdown=box.onpointermove=box.onlostpointercapture=null
      box.removeEventListener('wheel',wheel)
      box.replaceChildren()
    }
  },[clock,data,engine,marks])

  useLayoutEffect(()=>{
    const hidden=score.tracks.map(t=>t.channel).filter(ch=>muted.has(ch) || (solo.size>0 && !solo.has(ch)))
    configure.current({hidden,transpose,zoomX,zoomY})
  },[score,muted,solo,transpose,zoomX,zoomY])

  return <section className="roll" aria-label="Piano Roll" style={{height}}>
    <div role="separator" aria-label="Chiều cao Piano Roll" tabIndex={0} aria-valuenow={Math.round(height)}
      aria-valuemin={125} aria-valuemax={Math.round(innerHeight*.65)} className="grip"
      onKeyDown={e=>{if (['ArrowUp','ArrowDown'].includes(e.key)) changeHeight(height+(e.key==='ArrowUp'?20:-20))}}
      onPointerDown={e=>{handle.current=e.clientY+e.currentTarget.parentElement!.getBoundingClientRect().height;e.currentTarget.setPointerCapture(e.pointerId)}}
      onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId)) changeHeight(handle.current-e.clientY)}}/>
    <div className="rollBar">
      <Piano/><nav ref={strip} aria-label="Rehearsal Marks">{marks.map(({ms,label},i)=>
        <button key={i} title={label+' · '+(ms/1000).toFixed(3)+' s'} onClick={()=>engine.seek(ms)}>[{label}]</button>)}</nav>
      {zoomButtons('ngang',zoomX,horizontal)}
      {zoomButtons('dọc',zoomY,vertical)}
    </div>
    <div className="rollCanvas" ref={host} title="Bấm nốt hoặc kéo để tua · Cuộn hoặc kéo bàn phím để đổi vùng cao độ"/>
  </section>
}
