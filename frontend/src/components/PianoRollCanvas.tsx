import {useDimension} from '../preferences'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { minimalMotion } from '../motion'
import { MoveHorizontal, MoveVertical, Minus, Plus, Piano } from 'lucide-react'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import type { SpessaEngine } from '../player/SpessaEngine'
import { clamp, upper } from '../player/score'
import { RollScroll, geometry, jumps, keyboard, pianoPitch, render, rollData, ruler, type RollView } from '../player/pianoRoll'
import { FrameBudget } from '../player/frameBudget'

function zoomButtons(axis:string,zoom:number,change:(n:number)=>void) {
  return <div className="rollZoom">
    <button data-tooltip aria-label={'Thu nhỏ '+axis} disabled={zoom<=1} onClick={()=>change(zoom/2)}><Minus/></button>
    <button data-tooltip aria-label={'Đặt lại '+axis} onClick={()=>change(1)}>
      {axis==='ngang'?<MoveHorizontal/>:<MoveVertical/>}{zoom}×
    </button>
    <button data-tooltip aria-label={'Phóng to '+axis} disabled={zoom>=8} onClick={()=>change(zoom*2)}><Plus/></button>
  </div>
}

type Props={open:boolean;engine:SpessaEngine;clock:AudioClockMaster;omr?:boolean
  fps:React.RefObject<HTMLSpanElement|null>;onError:(message:string)=>void}
export default function PianoRollCanvas({engine,clock,open,omr,fps,onError}:Props) {
  const recognizing=useRef(omr)
  recognizing.current=omr
  const idle=useRef(()=>{})
  const {score,mix:{muted,solo,transpose}} = engine
  const data = useMemo(()=>rollData(score),[score])
  const marks = useMemo(()=>jumps(score),[score])
  const [zoomX,horizontal] = useState(1)
  const [zoomY,vertical] = useState(1)
  const [height,resize] = useDimension('height',clamp(innerHeight*.3,155,335),125,innerHeight*.65)
  const host = useRef<HTMLDivElement>(null)
  const strip = useRef<HTMLElement>(null)
  const followButton=useRef<HTMLButtonElement>(null)
  const follow=useRef(()=>{})
  const handle = useRef(0)
  const configure = useRef<(patch:Partial<RollView>)=>void>(()=>{})
  const changeHeight = (h:number)=>resize(clamp(h,125,innerHeight*.65))

  useLayoutEffect(()=>{
    const box=host.current!, nav=strip.current!
    const view:RollView={width:box.clientWidth,height:box.clientHeight,dpr:devicePixelRatio,
      zoomX:1,zoomY:1,pan:0,hidden:[],transpose:0}
    let canvas=document.createElement('canvas')
    let worker:Worker | undefined, ctx:CanvasRenderingContext2D | null=null
    const scroll=new RollScroll()
    const budget=new FrameBudget()
    let start=0,frames=0,sent=0
    let audition:number|undefined,playingKeys=false
    function badge(rate:number,paused=false) {
      if(!fps.current) return
      fps.current.textContent=Math.round(rate)+' FPS'
      const state=paused?'Nhàn rỗi':budget.level?'Tiết kiệm tải':'Tự động · Tối đa'
      fps.current.dataset.tooltip=state+' · '+budget.hz+' Hz · Mục tiêu '+Math.round(budget.target)+' FPS'
    }
    idle.current=()=>{
      start=frames=sent=0
      budget.idle()
      badge(0,true)
    }
    let busy=false, pending=false, active=-1, left=0
    let drag:{x:number;y:number;left:number;pan:number;origin:number;seek:boolean;moving:boolean} | undefined
    let detached=false, revision=-1, animation=0
    let returning:{left:number;start:number}|undefined
    const pill=followButton.current!
    let releaseX=0
    let headX=-Infinity,held=false,wasPlayingBeforeHold=false,blocked=false
    let previous=0, resumed=false
    const paint=()=>{
      if(busy) {pending=true;return}
      const now=Number(document.timeline.currentTime ?? clock.timestamp)
      const speed=engine.playing && !engine.counting ? engine.mix.speed : 0
      const wrapped=engine.mix.loop && clock.time<previous-100
      const reset=resumed || revision!==engine.transportRevision || wrapped
      resumed=false
      revision=engine.transportRevision
      previous=clock.time
      const ms=scroll.sample(engine.playing?clock.time:engine.read().ms,now,speed,reset)
      if(speed) engine.visualTime=ms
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
      const {leftAt,span,scale}=geometry(data,view)
      const target=leftAt(ms)
      if(returning) {
        const progress=minimalMotion()?1:clamp((now-returning.start)/280,0,1)
        left=target+(returning.left-target)*(1-progress)**3
        if(progress===1) returning=undefined
      } else if(drag?.seek) left=drag.left
      else if(detached) left=clamp(left,0,Math.max(0,data.duration-span))
      else left=target
      headX=ms<left || ms>left+span ? -Infinity : clamp(keyboard+(ms-left)*scale,keyboard,view.width-2)+1
      if(blocked && Math.abs(headX-releaseX)>14) blocked=false
      sent=engine.playing?performance.now():0
      if (worker) {
        busy=true
        worker.postMessage({ms,left,held,audition})
      } else if (ctx) {
        render(ctx,data,view,{ms,left,held,audition})
        drawn()
      }
    }
    function drawn() {
      busy=false
      if(sent && engine.playing) {
        budget.drawn(performance.now()-sent)
        frames++
      }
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
      width:box.clientWidth,height:box.clientHeight,dpr:budget.dpr(devicePixelRatio)
    }))
    observer.observe(box)
    // A monitor change can update devicePixelRatio without changing the CSS box.
    function monitor() {
      const dpr=budget.dpr(devicePixelRatio)
      if(view.dpr!==dpr) configure.current({dpr})
    }
    window.addEventListener('resize',monitor)
    const resync=()=>{resumed=true;idle.current()}
    document.addEventListener('visibilitychange',resync,true)
    const unsubscribe=clock.onFrame(()=>{
      if(!engine.playing) {paint();return}
      const now=clock.timestamp
      if(!start) start=now
      const level=budget.level
      const draw=budget.frame(now,recognizing.current,busy)
      if(now-start>=1000) {
        badge(1000*frames/(now-start))
        frames=0
        start=now
      }
      if(level!==budget.level) {
        view.dpr=budget.dpr(devicePixelRatio)
        view.reduced=budget.level>0
        worker?.postMessage({view})
      }
      if(draw) paint()
    })
    const pan=(value:number)=>configure.current({pan:clamp(value, -((data.high+data.low)/2),127-(data.high+data.low)/2)})
    function wheel(e:WheelEvent) {
      if(e.defaultPrevented) return
      e.preventDefault()
      if(document.querySelector('.popup,dialog[open]')) return
      pan(view.pan-Math.sign(e.deltaY)*3)
    }
    follow.current=()=>{
      detached=false
      pill.hidden=true
      if(minimalMotion()) {paint();return}
      returning={left,start:performance.now()}
      const step=()=>{
        if(!returning) return
        if(!engine.playing) paint()
        animation=requestAnimationFrame(step)
      }
      cancelAnimationFrame(animation)
      step()
    }
    function resume(e:Event) { if(e.type==='roll-follow' && detached) follow.current() }
    window.addEventListener('roll-follow',resume)
    function hold() {
      if(held || blocked || engine.counting) return
      held=true
      returning=undefined
      wasPlayingBeforeHold=engine.playing
      if(wasPlayingBeforeHold) engine.pause()
      paint()
    }
    function release() {
      if(!held) return
      held=false
      if(wasPlayingBeforeHold && !engine.playing) engine.resumeHold()
      wasPlayingBeforeHold=false
      paint()
    }
    function keyAt(e:PointerEvent) {
      const rect=box.getBoundingClientRect()
      const pitch=pianoPitch(e.clientX-rect.left,e.clientY-rect.top,data,view)
      if(pitch===audition) return
      audition=pitch
      if(pitch!==undefined) void engine.preview(pitch,true).catch(error=>onError('Không thể nghe thử · '+String(error)))
      paint()
    }
    function leave() {
      if(playingKeys) {
        playingKeys=false
        audition=undefined
        paint()
      }
      if(drag) return
      blocked=false
      release()
    }
    const onHead=(x:number,y:number)=>y>=0 && y<ruler && Math.abs(x-headX)<=14
    function down(e:PointerEvent) {
      if (!e.isPrimary || e.button!==0) return
      const rect=box.getBoundingClientRect()
      const head=onHead(e.clientX-rect.left,e.clientY-rect.top)
      const seek=head || (e.clientY-rect.top<ruler && e.clientX-rect.left>=keyboard)
      if(head) hold()
      else leave()
      box.setPointerCapture(e.pointerId)
      returning=undefined
      if(e.clientX-rect.left<keyboard && e.clientY-rect.top>=ruler) {
        playingKeys=true
        keyAt(e)
        return
      }
      drag={x:e.clientX,y:e.clientY,left,pan:view.pan,origin:rect.left,seek,moving:false}
      if(seek && !head) move(e)
    }
    function move(e:PointerEvent) {
      if(!e.isPrimary) return
      if(playingKeys) {keyAt(e);return}
      if(!drag) {
        const head=onHead(e.offsetX,e.offsetY)
        if(!head) leave()
        else if(e.pointerType==='mouse' && !e.buttons) hold()
        box.style.cursor=e.offsetX<keyboard && e.offsetY>=ruler?'pointer':
          head || (e.offsetY<ruler && e.offsetX>=keyboard)?'ew-resize':'grab'
        return
      }
      const {scale,row,span}=geometry(data,view)
      if(drag.seek) {
        engine.seek(clamp(drag.left+(e.clientX-drag.origin-keyboard)/scale,0,data.duration))
        return
      }
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y
      if(!drag.moving && Math.hypot(dx,dy)<4) return
      drag.moving=detached=true
      box.style.cursor='grabbing'
      pill.hidden=false
      left=clamp(drag.left-dx/scale,0,Math.max(0,data.duration-span))
      if(view.zoomY>1) pan(drag.pan+dy/row)
      else paint()
    }
    function end(e:PointerEvent) {
      if(playingKeys && e.isPrimary) {leave();return}
      if(!drag || !e.isPrimary) return
      const rect=box.getBoundingClientRect()
      releaseX=e.clientX-rect.left
      blocked=held && e.type==='pointerup' && e.clientY>=rect.top && e.clientY<rect.top+ruler
      drag=undefined
      release()
      box.style.cursor='grab'
      paint()
    }
    box.onpointerdown=down
    box.onpointermove=move
    box.onpointerleave=leave
    box.onpointerup=box.onpointercancel=box.onlostpointercapture=end
    window.addEventListener('blur',leave)
    box.addEventListener('wheel',wheel,{passive:false})
    return ()=>{
      idle.current()
      document.removeEventListener('visibilitychange',resync,true)
      window.removeEventListener('roll-follow',resume)
      cancelAnimationFrame(animation)
      engine.visualTime=undefined
      unsubscribe()
      observer.disconnect()
      window.removeEventListener('resize',monitor)
      worker?.terminate()
      window.removeEventListener('blur',leave)
      box.onpointerdown=box.onpointermove=box.onpointerleave=null
      box.onpointerup=box.onpointercancel=box.onlostpointercapture=null
      box.removeEventListener('wheel',wheel)
      box.replaceChildren()
    }
  },[clock,data,engine,marks,fps,onError])

  useLayoutEffect(()=>{
    if(!engine.playing) idle.current()
  },[engine.playing,clock])

  useLayoutEffect(()=>{
    const hidden=score.tracks.map(t=>t.channel).filter(ch=>muted.has(ch) || (solo.size>0 && !solo.has(ch)))
    configure.current({hidden,transpose,zoomX,zoomY})
  },[score,muted,solo,transpose,zoomX,zoomY])

  return <section className="roll" aria-label="Piano Roll" style={{height}} data-open={open} inert={!open}>
    <div role="separator" aria-label="Chiều cao Piano Roll" tabIndex={0} aria-valuenow={Math.round(height)}
      aria-valuemin={125} aria-valuemax={Math.round(innerHeight*.65)} className="grip"
      onKeyDown={e=>{if (['ArrowUp','ArrowDown'].includes(e.key)) changeHeight(height+(e.key==='ArrowUp'?20:-20))}}
      onPointerDown={e=>{handle.current=e.clientY+e.currentTarget.parentElement!.getBoundingClientRect().height;e.currentTarget.setPointerCapture(e.pointerId)}}
      onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId)) changeHeight(handle.current-e.clientY)}}/>
    <div className="rollBar">
      <Piano/><nav ref={strip} aria-label="Rehearsal Marks">{marks.map(({ms,label},i)=>
        <button key={i} data-tooltip aria-label={label+' · '+(ms/1000).toFixed(3)+' s'} onClick={()=>engine.seek(ms)}>[{label}]</button>)}</nav>
      {zoomButtons('ngang',zoomX,horizontal)}
      {zoomButtons('dọc',zoomY,vertical)}
    </div>
    <div className="rollCanvas" ref={host} data-tooltip aria-label="Bấm hoặc kéo phím để nghe thử · Kéo để xem · Tua trên thước ô nhịp · Cuộn để đổi cao độ"/>
    <button ref={followButton} hidden className="follow" onClick={()=>follow.current()}>Theo con trỏ</button>
  </section>
}
