import { setMotion, type MotionMode } from '../motion'
import { ToggleSwitch } from './ToggleSwitch'
import type { Preset } from '../audio/processing'
import { AnimatedPopover } from './Motion'
import { SelectDropdown } from './SelectDropdown'
import { KeyWheel } from './KeyWheel'
import { Bluetooth, X } from 'lucide-react'
import type { SpessaEngine } from '../player/SpessaEngine'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import { useLayoutEffect,useRef,useState } from 'react'

export default function Settings({engine,clock,close,motion}: {
  motion: React.HTMLAttributes<HTMLElement>
  engine: SpessaEngine; clock: AudioClockMaster; close: () => void
}) {
  const {mix,score} = engine
  const [mode,choose]=useState(document.documentElement.dataset.motion)
  const [offset,setOffset] = useState(clock.offsetMs)
  const panel=useRef<HTMLDivElement>(null)
  useLayoutEffect(()=>{
    const box=panel.current!, surface=box.firstElementChild!
    function contain(e:Event) {
      e.stopPropagation()
      if(!surface.contains(e.target as Node) || surface.scrollHeight<=surface.clientHeight ||
        (e instanceof WheelEvent && (e.deltaY<0 ? surface.scrollTop<=0 :
          surface.scrollTop+surface.clientHeight>=surface.scrollHeight-1))) e.preventDefault()
    }
    box.addEventListener('wheel',contain,{passive:false})
    box.addEventListener('touchmove',contain,{passive:false})
    return ()=>{
      box.removeEventListener('wheel',contain)
      box.removeEventListener('touchmove',contain)
    }
  },[])
  function toggle(key:'muted'|'solo', channel:number) {
    const channels = new Set(mix[key])
    if (channels.has(channel)) channels.delete(channel)
    else channels.add(channel)
    engine.configure({[key]:channels})
  }
  return <AnimatedPopover ref={panel} {...motion} className="settings popup" role="dialog" aria-label="Tùy chỉnh">
    <div className="row"><h2>Tùy chỉnh</h2><button data-tooltip aria-label="Đóng" onClick={close}><X/></button></div>
    <h3 className="menu-section-label">Giao diện &amp; tông</h3>
    <div className="row">Hiệu ứng chuyển động
      <SelectDropdown aria-label="Hiệu ứng chuyển động" value={mode} onChange={e=>{
        const next=e.target.value as MotionMode
        setMotion(next)
        choose(next)
      }}>
        <option value="full">Đầy đủ</option>
        <option value="auto">Tự động</option>
        <option value="minimal">Tối giản</option>
        <option value="off">Tắt</option>
      </SelectDropdown>
    </div>
    <div className="row">Chuyển tông
      <KeyWheel engine={engine}/>
    </div>
    <h3 className="menu-section-label">Phát &amp; luyện tập</h3>
    <div className="row"><span><Bluetooth size={16}/>Độ lệch Bluetooth</span>
      <button data-tooltip aria-label="Đặt lại độ lệch" onClick={()=>{clock.offsetMs=0; setOffset(0)}}>{offset} ms</button>
    </div>
    <input className="full" type="range" aria-label="Độ lệch Bluetooth" min={-250} max={250} step={1}
      style={{'--progress':(offset+250)/5+'%'} as React.CSSProperties}
      value={offset} onChange={e=>{clock.offsetMs=+e.target.value; setOffset(clock.offsetMs)}}/>
    <div className="row"><label>Máy đếm nhịp <ToggleSwitch label="Máy đếm nhịp" checked={mix.metronome} change={value=>engine.configure({metronome:value})}/></label>
      <label>Đếm vào <SelectDropdown value={mix.count} aria-label="Đếm vào" disabled={engine.counting}
        onChange={e=>engine.configure({count:+e.target.value})}>
        <option value={0}>Tắt</option><option value={1}>1 ô</option><option value={2}>2 ô</option>
      </SelectDropdown></label>
    </div>
    <div className="row"><label>Lặp A–B <ToggleSwitch label="Lặp A–B" checked={mix.loop} change={value=>engine.configure({loop:value})}/></label>
      {(['a','b'] as const).map(k=><label key={k}>{k.toUpperCase()}
        <SelectDropdown aria-label={'Ô '+k.toUpperCase()} value={mix[k]} onChange={e=>engine.configure({[k]:+e.target.value})}>
          {score.meta.bars.map((bar,i)=><option key={i} value={i} disabled={k==='a'?i>mix.b:i<mix.a}>
            {bar.number}{bar.pass>1?' · '+bar.pass:''}</option>)}
        </SelectDropdown></label>)}
    </div>
    <div className="row">Chia phách<ToggleSwitch label="Chia phách" checked={mix.subdivision}
      change={subdivision=>engine.configure({subdivision})}/></div>
    <h3 className="menu-section-label">Âm thanh</h3>
    <div className="row">Chế độ âm thanh
      <SelectDropdown aria-label="Chế độ âm thanh" value={mix.preset}
        onChange={e=>engine.configure({preset:e.target.value as Preset,reverb:e.target.value==='hall'?2:0})}>
        <option value="standard">Chuẩn</option><option value="hall">Hòa nhạc</option>
        <option value="bass">Tăng Bass</option><option value="clarity">Rõ nét</option>
      </SelectDropdown>
    </div>
    <div className="row">Smart Bass Boost<ToggleSwitch label="Smart Bass Boost" checked={mix.bassBoost}
      change={bassBoost=>engine.configure({bassBoost})}/></div>
    <div className="row">Âm vang
      <SelectDropdown aria-label="Âm vang" value={mix.reverb} onChange={e=>engine.configure({reverb:+e.target.value as 0|1|2})}>
        <option value="0">Tắt</option><option value="1">Nhẹ</option><option value="2">Sâu</option>
      </SelectDropdown>
    </div>
    <div className="row mixer"><h3 className="menu-section-label">Mixer</h3><small>{score.tracks.length} kênh</small>
      <button onClick={()=>engine.configure({muted:new Set(),solo:new Set()})}>Đặt lại</button>
    </div>
    {score.tracks.map(({channel,name,color})=><div className="channel" key={channel}>
      <i style={{background:color}}/><span>{name}</span>
      <small>Cổng {Math.floor(channel/16)+1} · Ch{channel%16+1}</small>
      <button data-tooltip aria-label={'Tắt tiếng '+name+' '+channel} aria-pressed={mix.muted.has(channel)}
        onClick={()=>toggle('muted',channel)}>M</button>
      <button data-tooltip aria-label={'Solo '+name+' '+channel} aria-pressed={mix.solo.has(channel)}
        onClick={()=>toggle('solo',channel)}>S</button>
    </div>)}
  </AnimatedPopover>
}
