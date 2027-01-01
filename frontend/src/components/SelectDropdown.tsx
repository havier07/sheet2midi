import { AnimatedPopover } from './Motion'
import { useId, useLayoutEffect, useRef, useState, type ComponentPropsWithoutRef } from 'react'
import { createPortal } from 'react-dom'
import { usePresence } from './usePresence'

// Keep form semantics, type-ahead, labels and native change events on the select.
export function SelectDropdown(props:ComponentPropsWithoutRef<'select'>) {
  const id=useId()
  const trigger=useRef<HTMLSelectElement>(null)
  const list=useRef<HTMLDivElement>(null)
  const [index,highlight]=useState(-1)
  const open=index>=0 && !props.disabled
  const menu=usePresence(open)
  const close=()=>highlight(-1)
  const select=trigger.current
  const options=menu.content && select ? Array.from(select.options) : []
  function choose(i:number) {
    if(!select || !options[i] || options[i].disabled) return
    if(i!==select.selectedIndex) {
      select.selectedIndex=i
      select.dispatchEvent(new Event('change',{bubbles:true}))
    }
    close()
  }
  useLayoutEffect(()=>{
    if(!open) return close()
    const node=trigger.current!, box=list.current!
    function position() {
      const rect=node.getBoundingClientRect()
      const above=innerHeight-rect.bottom<Math.min(300,box.firstElementChild!.scrollHeight+16) && rect.top>innerHeight-rect.bottom
      const right=rect.left+Math.max(rect.width,box.offsetWidth)>innerWidth-8
      Object.assign(box.style,{
        minWidth:rect.width+'px',maxHeight:Math.min(300,(above?rect.top:innerHeight-rect.bottom)-14)+'px',
        top:above?'auto':rect.bottom+6+'px',bottom:above?innerHeight-rect.top+6+'px':'auto',
        left:right?'auto':rect.left+'px',right:right?innerWidth-rect.right+'px':'auto',
        transformOrigin:(above?'bottom':'top')+(right?' right':' left')
      })
    }
    position()
    function outside(e:Event) {
      if(e.type==='scroll') {
        if((e.target as Node).contains(node)) position()
        return
      }
      if(!box.contains(e.target as Node) && e.target!==node) close()
    }
    document.addEventListener('pointerdown',outside,true)
    document.addEventListener('scroll',outside,true)
    window.addEventListener('resize',close)
    return ()=>{
      document.removeEventListener('pointerdown',outside,true)
      document.removeEventListener('scroll',outside,true)
      window.removeEventListener('resize',close)
    }
  },[open])
  useLayoutEffect(()=>{
    if(open) list.current?.firstElementChild?.children[index]?.scrollIntoView({block:'nearest'})
  },[index,open])
  return <>
    <select {...props} className={("darkSelect "+(props.className??"")).trim()} ref={trigger} aria-expanded={open} aria-controls={open?id:undefined}
      aria-activedescendant={open?id+'-'+index:undefined}
      onPointerDown={e=>{
        if(e.button!==0 || props.disabled) return
        e.preventDefault()
        e.currentTarget.focus({preventScroll:true})
        highlight(open?-1:e.currentTarget.selectedIndex)
      }}
      onClick={e=>{e.preventDefault();if(e.detail===0) highlight(open?-1:e.currentTarget.selectedIndex)}}
      onMouseDown={e=>e.preventDefault()}
      onBlur={close}
      onKeyDown={e=>{
        const key=e.key
        if(!open && !['Enter',' ','F4','ArrowUp','ArrowDown'].includes(key)) return
        if(key==='Tab') return close()
        e.preventDefault()
        e.stopPropagation()
        if(!open) return highlight(e.currentTarget.selectedIndex)
        if(key==='Escape'||key==='F4') return close()
        if(key==='Enter'||key===' ') return choose(index)
        const step=key==='ArrowUp'||key==='End'?-1:1
        let i=key==='Home'?0:key==='End'?options.length-1:index+step
        if(!['ArrowUp','ArrowDown','Home','End'].includes(key)) {
          if(key.length!==1) return
          i=options.findIndex(o=>!o.disabled && o.text.toLowerCase().startsWith(key.toLowerCase()))
        }
        while(options[i]?.disabled) i+=step
        if(options[i]) highlight(i)
      }}/>
    {menu.content && createPortal(<AnimatedPopover ref={list} id={id} className="popup choices" role="listbox"
      aria-label={props['aria-label']??props.title} {...menu.props} onMouseDown={e=>e.preventDefault()}>
      {options.map((o,i)=><div key={i} id={id+'-'+i} role="option" aria-selected={o.selected}
        aria-disabled={o.disabled} data-active={index===i} onClick={()=>choose(i)}>{o.text}</div>)}
    </AnimatedPopover>,trigger.current?.closest('dialog')??document.body)}
  </>
}
