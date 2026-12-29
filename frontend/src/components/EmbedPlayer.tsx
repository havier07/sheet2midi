import { useEffect, useState, type ReactNode } from 'react'
import type { SpessaEngine } from '../player/SpessaEngine'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import { validJob } from '../player/score'

const query = new URLSearchParams(location.search)
function parentOrigin() {
  if (parent===window) return
  try {
    const url = new URL(query.get('parent_origin') || document.referrer)
    if (/^https?:$/.test(url.protocol)) return url.origin
  } catch { /* No referrer: parent_origin must be supplied explicitly. */ }
}
const origin=parentOrigin()
export function send(type:string,job_id:string,detail:object={}) {
  if (origin) parent.postMessage({source:'sheet2midi',type,job_id,...detail},origin)
}
function listen(receive:(data:Record<string,unknown>)=>void) {
  const listener=(e:MessageEvent)=>{
    if (origin && e.source===parent && e.origin===origin && e.data && typeof e.data==='object') receive(e.data)
  }
  window.addEventListener('message',listener)
  return ()=>window.removeEventListener('message',listener)
}

export default function EmbedPlayer({children}:{children:(id:string)=>ReactNode}) {
  const [id,load]=useState(query.get('job_id') ?? '')
  useEffect(()=>listen(data=>{
    if (data.type!=='loadJob') return
    if (validJob(data.job_id)) load(data.job_id)
    else send('error',id,{message:'Mã bản nhạc không hợp lệ'})
  }),[id])
  useEffect(()=>{ if (!id) send('waiting','') },[id])
  return id ? children(id) : <div className="status">Đang chờ bản nhạc…</div>
}

export function EmbedControls({engine,clock,play,error}:{
  engine:SpessaEngine;clock:AudioClockMaster;play:()=>void;error:string
}) {
  const {id,timing:{duration}}=engine.score
  useEffect(()=>{ if (error) send('error',id,{message:error}) },[error,id])
  useEffect(()=>listen(data=>{
    if (data.job_id!==undefined && data.job_id!==id) return
    switch (data.type) {
      case 'play': if (!engine.playing) play(); break
      case 'pause': engine.pause(); break
      case 'seek':
        if (typeof data.ms==='number' && Number.isFinite(data.ms)) engine.seek(data.ms)
        break
    }
  }),[engine,id,play])
  useEffect(()=>{
    send('ready',id,{duration_ms:duration})
    let previous=-Infinity, playing=false
    const report=()=>{
      if (clock.time===previous && playing===engine.playing) return
      previous=clock.time
      playing=engine.playing
      send('progress',id,{ms:previous,duration_ms:duration,playing})
    }
    report()
    const timer=window.setInterval(report,100)
    return ()=>clearInterval(timer)
  },[clock,engine,id,duration])
  return null
}
