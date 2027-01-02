import {useLayoutEffect,useRef,useState} from 'react'
import {ChevronDown,Minus,Plus} from 'lucide-react'
import {clamp} from '../player/score'
import {AnimatedPopover} from './Motion'
import {usePresence} from './usePresence'
import {fromSlider,speedStep,toSlider} from '../player/speed'

const presets=[.25,.5,.75,.9,1,1.1,1.25,1.5,1.75,2]

type Props={speed:number;open:boolean;disabled:boolean;toggle:()=>void;change:(n:number)=>void}
export default function SpeedPopover({speed,open,disabled,toggle,change}:Props) {
  const menu=usePresence(open)
  const trigger=useRef<HTMLButtonElement>(null)
  const popup=useRef<HTMLDivElement>(null)
  const [draft,write]=useState<string>()
  const fine=useRef(false)
  const timer=useRef(0)
  const repeated=useRef(false)
  const current=useRef(speed)
  current.current=speed
  function stop() {clearTimeout(timer.current)}
  function step(dir:number,shift:boolean) {apply(speedStep(current.current,dir,shift))}
  function repeat(dir:number) {
    return {
      onPointerDown(e:React.PointerEvent<HTMLButtonElement>) {
        if(e.button!==0 || !e.isPrimary) return
        e.currentTarget.setPointerCapture(e.pointerId)
        stop()
        repeated.current=false
        const tick=()=>{
          repeated.current=true
          step(dir,e.shiftKey)
          timer.current=window.setTimeout(tick,92)
        }
        timer.current=window.setTimeout(tick,350)
      },
      onPointerUp:stop,onLostPointerCapture:stop,onPointerCancel:stop,
      onClick(e:React.MouseEvent) {
        if(!e.detail || !repeated.current) step(dir,e.shiftKey)
      },
    }
  }
  useLayoutEffect(()=>{
    if(!open || disabled) return
    const input=popup.current!.querySelector<HTMLInputElement>('input[type=number]')!
    function wheel(e:WheelEvent) {
      e.preventDefault()
      if(e.deltaY) step(-Math.sign(e.deltaY),e.shiftKey)
    }
    function shift(e:KeyboardEvent) {fine.current=e.shiftKey}
    function blur() {stop();fine.current=false}
    input.addEventListener('wheel',wheel,{passive:false})
    window.addEventListener('blur',blur)
    window.addEventListener('keydown',shift)
    window.addEventListener('keyup',shift)
    return ()=>{
      blur()
      input.removeEventListener('wheel',wheel)
      window.removeEventListener('blur',blur)
      window.removeEventListener('keydown',shift)
      window.removeEventListener('keyup',shift)
    }
  },[open,disabled])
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
        <button aria-label="Giảm tốc độ" disabled={disabled||speed<=.25} {...repeat(-1)}><Minus size={16}/></button>
        <label><input type="number" aria-label="Tốc độ phát" inputMode="decimal" min=".25" max="4" step=".01"
          disabled={disabled} value={draft??speed} onChange={e=>write(e.target.value)}
          onKeyDown={e=>{if(e.key==='Enter') {e.preventDefault();trigger.current?.focus()}
            if(e.key==='Escape') {e.currentTarget.value=String(speed);write(undefined)}}}
          onBlur={e=>apply(e.currentTarget.valueAsNumber)}/>×</label>
        <button aria-label="Tăng tốc độ" disabled={disabled||speed>=4} {...repeat(1)}><Plus size={16}/></button>
      </div>
      <div className="speedRail">
      <input type="range" aria-label="Điều chỉnh tốc độ" aria-valuetext={speed+'×'} min={0} max={2000}
        onDoubleClick={()=>apply(1)} onPointerDown={e=>{fine.current=e.shiftKey}}
        style={{'--progress':pos/20+'%'} as React.CSSProperties}
        value={pos} disabled={disabled} onKeyDown={e=>{
          if(!['ArrowLeft','ArrowDown','ArrowRight','ArrowUp'].includes(e.key)) return
          e.preventDefault()
          apply(speed+(['ArrowLeft','ArrowDown'].includes(e.key)?-.01:.01))
        }} onChange={e=>apply(fromSlider(+e.target.value,fine.current))}/>
      <i aria-hidden="true"/>
      </div>
      <div className="speedPresets">{presets.map(n=>
        <button key={n} disabled={disabled} aria-pressed={n===speed} onClick={()=>apply(n)}>{n}×</button>)}</div>
    </AnimatedPopover>}
  </div>
}
