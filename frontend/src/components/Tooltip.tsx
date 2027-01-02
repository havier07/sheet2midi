import { AnimatedPopover } from './Motion'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { usePresence } from './usePresence'

export function Tooltip() {
  const [anchor,setAnchor]=useState<{el:HTMLElement;text:string}>()
  const tip=usePresence(anchor)
  const node=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    let timer:number
    let target:HTMLElement | undefined
    function hide() {
      clearTimeout(timer)
      target=undefined
      setAnchor(undefined)
    }
    function label(el:HTMLElement) {
      return el.dataset.tooltip==='true' ? el.getAttribute('aria-label') : el.dataset.tooltip
    }
    function show(e:Event) {
      if(e instanceof PointerEvent && (e.pointerType!=='mouse'||e.buttons)) return
      const el=(e.target as Element).closest<HTMLElement>('[data-tooltip]')
      if(!el || !label(el) || el===target || (e.type==='focusin' && !el.matches(':focus-visible'))) return
      hide()
      target=el
      timer=window.setTimeout(()=>{
        const text=label(el)
        if(!el.isConnected || !text) return
        setAnchor({el,text})
      },350)
    }
    function leave(e:MouseEvent | FocusEvent) {
      if(!target?.contains(e.relatedTarget as Node)) hide()
    }
    document.addEventListener('pointerover',show)
    document.addEventListener('focusin',show)
    document.addEventListener('pointerout',leave)
    document.addEventListener('focusout',leave)
    const events=['pointerdown','keydown','scroll']
    for(const event of events) document.addEventListener(event,hide,true)
    return ()=>{
      clearTimeout(timer)
      document.removeEventListener('pointerover',show)
      document.removeEventListener('focusin',show)
      document.removeEventListener('pointerout',leave)
      document.removeEventListener('focusout',leave)
      for(const event of events) document.removeEventListener(event,hide,true)
    }
  },[])
  useLayoutEffect(()=>{
    if(!anchor) return
    const el=node.current!
    function place() {
      const rect=anchor!.el.getBoundingClientRect()
      const above=rect.top>el.offsetHeight+10
      el.style.transformOrigin=above?'bottom center':'top center'
      el.style.left=Math.max(6,Math.min(innerWidth-el.offsetWidth-6,rect.left+(rect.width-el.offsetWidth)/2))+'px'
      const top=above ? rect.top-el.offsetHeight-7 : rect.bottom+7
      el.style.top=Math.max(6,Math.min(innerHeight-el.offsetHeight-6,top))+'px'
    }
    el.showPopover?.()
    place()
    const observer=new MutationObserver(()=>{
      const {tooltip}=anchor.el.dataset
      const text=tooltip==='true'?anchor.el.getAttribute('aria-label'):tooltip
      setAnchor(text?{el:anchor.el,text}:undefined)
    })
    observer.observe(anchor.el,{attributes:true,attributeFilter:['aria-label','data-tooltip']})
    window.addEventListener('resize',place)
    return ()=>{observer.disconnect();window.removeEventListener('resize',place)}
  },[anchor])
  return tip.content && <AnimatedPopover className="hint" role="tooltip" popover="manual" ref={node}
    {...tip.props}>{tip.content.text}</AnimatedPopover>
}
