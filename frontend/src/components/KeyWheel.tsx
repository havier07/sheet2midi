import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown, Minus, Plus } from 'lucide-react'
import { minimalMotion } from '../motion'
import { keyName, label, shortest } from '../player/key'
import type { SpessaEngine } from '../player/SpessaEngine'
import { clamp } from '../player/score'
import { AnimatedPopover } from './Motion'
import { usePresence } from './usePresence'

const row=34
export function KeyWheel({engine}:{engine:SpessaEngine}) {
  const offset=engine.mix.transpose, key=engine.score.originalKey
  const [open,setOpen]=useState(false)
  const menu=usePresence(open)
  const trigger=useRef<HTMLButtonElement>(null)
  const panel=useRef<HTMLDivElement>(null)
  const [position,setPosition]=useState(offset)
  const current=useRef(offset), goal=useRef(offset), frame=useRef(0)
  const drag=useRef<{start:number;y:number;t:number;v:number;value:number}|undefined>(undefined)
  function display(n:number) {current.current=n;setPosition(n)}
  function move(to:number) {
    goal.current=to
    cancelAnimationFrame(frame.current)
    function tick() {
      const d=goal.current-current.current
      if(minimalMotion() || Math.abs(d)<.01) {display(goal.current);return}
      display(current.current+d*.32)
      frame.current=requestAnimationFrame(tick)
    }
    tick()
  }
  function pick(n:number) {
    move(n)
    engine.configure({transpose:shortest(n)})
  }
  function adjust(n:number) {
    if(open) move(goal.current+n-offset)
    engine.configure({transpose:n})
  }
  useLayoutEffect(()=>{
    if(!open) return
    const box=panel.current!, button=trigger.current!
    goal.current=engine.mix.transpose
    display(goal.current)
    const list=box.querySelector<HTMLElement>('[role=listbox]')!
    function place() {
      const rect=button.getBoundingClientRect()
      const below=rect.bottom+box.offsetHeight+8<innerHeight
      box.style.left=clamp(rect.left+rect.width/2-box.offsetWidth/2,6,innerWidth-box.offsetWidth-6)+'px'
      box.style.top=Math.max(4,below?rect.bottom+5:rect.top-box.offsetHeight-5)+'px'
      box.style.transformOrigin=below?'top center':'bottom center'
    }
    function outside(e:Event) {
      if(!box.contains(e.target as Node) && !button.parentElement?.contains(e.target as Node)) setOpen(false)
    }
    function block(e:Event) {
      e.preventDefault()
      e.stopPropagation()
    }
    function scroll(e:WheelEvent) {
      block(e)
      if(list.contains(e.target as Node) && e.deltaY) pick(goal.current+Math.sign(e.deltaY)*clamp(Math.round(Math.abs(e.deltaY)/100),1,5))
    }
    place()
    list.focus({preventScroll:true})
    box.addEventListener('touchmove',block,{passive:false})
    box.addEventListener('wheel',scroll,{passive:false})
    document.addEventListener('pointerdown',outside,true)
    document.addEventListener('focusin',outside,true)
    document.addEventListener('scroll',place,true)
    window.addEventListener('resize',place)
    return ()=>{
      cancelAnimationFrame(frame.current)
      drag.current=undefined
      box.removeEventListener('touchmove',block)
      box.removeEventListener('wheel',scroll)
      document.removeEventListener('pointerdown',outside,true)
      document.removeEventListener('focusin',outside,true)
      document.removeEventListener('scroll',place,true)
      window.removeEventListener('resize',place)
    }
  },[open,engine])
  const center=Math.round(position)
  return <div className="counter">
    <button data-tooltip aria-label="Giảm bán cung" disabled={offset<=-12} onClick={()=>adjust(offset-1)}><Minus/></button>
    <button ref={trigger} className="keyName" data-original={offset===0} aria-expanded={open} aria-haspopup="listbox" aria-description={keyName(key,offset)+' ('+label(offset)+')'} data-tooltip aria-label="Chọn tông"
      onClick={()=>setOpen(!open)}>{keyName(key,offset)} ({label(offset)})<ChevronDown/></button>
    <button data-tooltip aria-label="Tăng bán cung" disabled={offset>=12} onClick={()=>adjust(offset+1)}><Plus/></button>
    {menu.content && createPortal(<AnimatedPopover ref={panel} className="popup keyMenu" {...menu.props}
      onKeyDown={e=>{
        if(e.key==='ArrowUp'||e.key==='ArrowDown') pick(goal.current+(e.key==='ArrowUp'?-1:1))
        else if(e.key==='Escape'||(e.key==='Enter' && e.target===e.currentTarget.querySelector('[role=listbox]'))) {
          setOpen(false);trigger.current?.focus()
        } else return
        e.preventDefault();e.stopPropagation()
      }}>
      <div role="listbox" aria-label="Chọn tông" tabIndex={0} className="keyWheel" aria-activedescendant="keyCenter"
        onPointerDown={e=>{
          if(!e.isPrimary||e.button!==0) return
          cancelAnimationFrame(frame.current)
          e.currentTarget.setPointerCapture(e.pointerId)
          drag.current={start:e.clientY,y:e.clientY,t:e.timeStamp,v:0,value:current.current}
        }} onPointerMove={e=>{
          const d=drag.current
          if(!d || !e.isPrimary) return
          d.v=(d.y-e.clientY)/Math.max(8,e.timeStamp-d.t)
          d.t=e.timeStamp;d.y=e.clientY
          display(d.value+(d.start-d.y)/row)
        }} onPointerUp={e=>{
          const d=drag.current
          if(!d || !e.isPrimary) return
          drag.current=undefined
          const y=e.clientY-e.currentTarget.getBoundingClientRect().top
          const inertia=minimalMotion()||e.timeStamp-d.t>90?0:clamp(d.v*2,-3,3)
          pick(Math.round(current.current+(Math.abs(d.start-e.clientY)<4?y/row-2.5:inertia)))
        }} onPointerCancel={()=>{drag.current=undefined;move(goal.current)}}>
        {[-3,-2,-1,0,1,2,3].map(i=>{
          const n=center+i, delta=n-position
          const value=n===goal.current && Math.abs(offset)===12?offset:shortest(n)
          return <div key={n} role="option" data-original={value===0} id={i===0?'keyCenter':undefined} aria-selected={i===0}
            style={{transform:'translateY('+row*(2+delta)+'px) scale('+(1-.07*Math.abs(delta))+')'}}>
            {keyName(key,n)} ({label(value)})</div>
        })}
      </div>
      <button onClick={()=>{pick(0);setOpen(false);trigger.current?.focus()}}>Về gốc</button>
    </AnimatedPopover>,document.body)}
  </div>
}
