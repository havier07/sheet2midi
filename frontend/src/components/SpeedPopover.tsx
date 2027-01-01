import {useLayoutEffect,useRef,useState} from 'react'
import {ChevronDown,Minus,Plus} from 'lucide-react'
import {clamp} from '../player/score'
import {AnimatedPopover} from './Motion'
import {usePresence} from './usePresence'

const presets=[.25,.5,.75,.9,1,1.1,1.25,1.5,1.75,2]
export const speedStep=(value:number,dir:number)=>clamp(Math.round(value*100+dir*10)/100,.25,4)

// 70% of the track covers the first 175 hundredths, the rest covers 200.
const toSlider=(rate:number)=>Math.round(rate<=2?(rate-.25)*800:1400+(rate-2)*300)
const fromSlider=(x:number)=>Math.round(x<=1400?25+x/8:200+(x-1400)/3)/100

type Props={speed:number;open:boolean;disabled:boolean;toggle:()=>void;change:(n:number)=>void}
export default function SpeedPopover({speed,open,disabled,toggle,change}:Props) {
  const menu=usePresence(open)
  const trigger=useRef<HTMLButtonElement>(null)
  const popup=useRef<HTMLDivElement>(null)
  const [draft,write]=useState<string>()
  useLayoutEffect(()=>{
    write(undefined)
    if(!open) return
    const box=popup.current!, button=trigger.current!
    function position() {
      const r=button.getBoundingClientRect()
      box.style.maxHeight=Math.max(80,r.top-18)+'px'
      box.style.left=clamp(r.left+r.width/2-box.offsetWidth/2,8,innerWidth-box.offsetWidth-8)+'px'
      box.style.bottom=innerHeight-r.top+10+'px'
    }
    function commitOutside(e:PointerEvent) {
      const input=box.querySelector('input[type=number]')
      if(input instanceof HTMLInputElement && input===document.activeElement && !box.contains(e.target as Node)) input.blur()
    }
    position()
    document.addEventListener('pointerdown',commitOutside,true)
    window.addEventListener('resize',position)
    return ()=>{
      document.removeEventListener('pointerdown',commitOutside,true)
      window.removeEventListener('resize',position)
    }
  },[open])
  function apply(n:number) {
    write(undefined)
    if(!disabled && Number.isFinite(n)) change(clamp(Math.round(n*100)/100,.25,4))
  }
  const pos=toSlider(speed)
  return <div className="speed" onKeyDown={e=>{
    if(open && e.key==='Escape') {
      e.stopPropagation()
      write(undefined)
      toggle()
      trigger.current?.focus()
    }
  }} onBlur={e=>{if(open && e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) toggle()}}>
    <button ref={trigger} aria-label="Tốc độ" aria-description={speed+'×'} data-tooltip aria-expanded={open} aria-haspopup="dialog"
      disabled={disabled} onClick={toggle} value={speed}>{speed}×<ChevronDown size={14}/></button>
    {menu.content && <AnimatedPopover ref={popup} className="popup speedMenu" role="dialog" aria-label="Tốc độ phát" {...menu.props}>
      <div className="row"><h2>Tốc độ phát</h2>
        <button aria-label="Giảm tốc độ" disabled={disabled||speed<=.25} onClick={()=>apply(speedStep(speed,-1))}><Minus size={16}/></button>
        <label><input type="number" aria-label="Tốc độ phát" inputMode="decimal" min=".25" max="4" step=".01"
          disabled={disabled} value={draft??speed} onChange={e=>write(e.target.value)}
          onKeyDown={e=>{if(e.key==='Enter') {e.preventDefault();trigger.current?.focus()}
            if(e.key==='Escape') {e.currentTarget.value=String(speed);write(undefined)}}}
          onBlur={e=>apply(e.currentTarget.valueAsNumber)}/>×</label>
        <button aria-label="Tăng tốc độ" disabled={disabled||speed>=4} onClick={()=>apply(speedStep(speed,1))}><Plus size={16}/></button>
      </div>
      <input type="range" aria-label="Điều chỉnh tốc độ" aria-valuetext={speed+'×'} min={0} max={2000}
        style={{'--progress':pos/20+'%'} as React.CSSProperties}
        value={pos} disabled={disabled} onKeyDown={e=>{
          if(!['ArrowLeft','ArrowDown','ArrowRight','ArrowUp'].includes(e.key)) return
          e.preventDefault()
          apply(speed+(['ArrowLeft','ArrowDown'].includes(e.key)?-.01:.01))
        }} onChange={e=>apply(fromSlider(+e.target.value))}/>
      <div className="speedPresets">{presets.map(n=>
        <button key={n} disabled={disabled} aria-pressed={n===speed} onClick={()=>apply(n)}>{n}×</button>)}</div>
    </AnimatedPopover>}
  </div>
}
