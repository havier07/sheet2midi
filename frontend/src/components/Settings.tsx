import { Bluetooth, Minus, Plus, X } from 'lucide-react'
import type { SpessaEngine } from '../player/SpessaEngine'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import { useState } from 'react'

export default function Settings({engine,clock,close}: {
  engine: SpessaEngine; clock: AudioClockMaster; close: () => void
}) {
  const {mix,score} = engine
  const [offset,setOffset] = useState(clock.offsetMs)
  function toggle(key:'muted'|'solo', channel:number) {
    const channels = new Set(mix[key])
    if (channels.has(channel)) channels.delete(channel)
    else channels.add(channel)
    engine.configure({[key]:channels})
  }
  return <section className="settings popup" role="dialog" aria-label="Tùy chỉnh">
    <div className="row"><h2>Tùy chỉnh</h2><button title="Đóng" onClick={close}><X/></button></div>
    <div className="row">Âm lượng
      <input type="range" aria-label="Âm lượng" value={mix.volume} min={0} max={1} step={.01}
        onChange={e=>engine.configure({volume:+e.target.value})}/>
      <output>{Math.round(100*mix.volume)}%</output></div>
    <div className="row">Chuyển tông
      <div className="counter">
        <button title="Giảm bán cung" disabled={mix.transpose<=-12} onClick={()=>engine.configure({transpose:mix.transpose-1})}><Minus/></button>
        <button title="Tông gốc" onClick={()=>engine.configure({transpose:0})}>{mix.transpose>0?'+':''}{mix.transpose}</button>
        <button title="Tăng bán cung" disabled={mix.transpose>=12} onClick={()=>engine.configure({transpose:mix.transpose+1})}><Plus/></button>
      </div>
    </div>
    <div className="row"><span><Bluetooth size={16}/>Độ lệch Bluetooth</span>
      <button title="Đặt lại độ lệch" onClick={()=>{clock.offsetMs=0; setOffset(0)}}>{offset} ms</button>
    </div>
    <input className="full" type="range" aria-label="Độ lệch Bluetooth" min={-250} max={250} step={1}
      value={offset} onChange={e=>{clock.offsetMs=+e.target.value; setOffset(clock.offsetMs)}}/>
    <div className="row"><label>Máy đếm nhịp <input type="checkbox" checked={mix.metronome}
      onChange={e=>engine.configure({metronome:e.target.checked})}/></label>
      <label>Đếm vào <select value={mix.count} aria-label="Đếm vào" disabled={engine.counting}
        onChange={e=>engine.configure({count:+e.target.value})}>
        <option value={0}>Tắt</option><option value={1}>1 ô</option><option value={2}>2 ô</option>
      </select></label>
    </div>
    <div className="row"><label>Lặp A–B <input type="checkbox" checked={mix.loop}
      onChange={e=>engine.configure({loop:e.target.checked})}/></label>
      {(['a','b'] as const).map(k=><label key={k}>{k.toUpperCase()}
        <select aria-label={'Ô '+k.toUpperCase()} value={mix[k]} onChange={e=>engine.configure({[k]:+e.target.value})}>
          {score.meta.bars.map((bar,i)=><option key={i} value={i} disabled={k==='a'?i>mix.b:i<mix.a}>
            {bar.number}{bar.pass>1?' · '+bar.pass:''}</option>)}
        </select></label>)}
    </div>
    <div className="row mixer"><h2>Mixer</h2><small>{score.tracks.length} kênh</small>
      <button onClick={()=>engine.configure({muted:new Set(),solo:new Set()})}>Đặt lại</button>
    </div>
    {score.tracks.map(({channel,name,color})=><div className="channel" key={channel}>
      <i style={{background:color}}/><span>{name}</span>
      <small>Cổng {Math.floor(channel/16)+1} · Ch{channel%16+1}</small>
      <button title={'Tắt tiếng '+name+' '+channel} aria-pressed={mix.muted.has(channel)}
        onClick={()=>toggle('muted',channel)}>M</button>
      <button title={'Solo '+name+' '+channel} aria-pressed={mix.solo.has(channel)}
        onClick={()=>toggle('solo',channel)}>S</button>
    </div>)}
  </section>
}
