import {Filename} from './Filename'
import { SelectDropdown } from './SelectDropdown'
import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Pause, Play, Square } from 'lucide-react'
import type { AlphaTabApi } from '@coderline/alphatab'

export const extensions='.gp3,.gp4,.gp5,.gpx,.gp'
export function accepts(file:File) { return /\.(gp[345x]?)$/i.test(file.name) }

export default function GuitarProViewer({file,close,progress}:{file:File;close:()=>void;progress?:React.ReactNode}) {
  const root=useRef<HTMLDivElement>(null)
  const api=useRef<AlphaTabApi | null>(null)
  const [playing,setPlaying]=useState(false)
  const [ready,setReady]=useState(false)
  const [error,setError]=useState('')
  const [tracks,setTracks]=useState<string[]>([])
  const [index,select]=useState(0)
  useEffect(()=>{
    let disposed=false
    const fail=(err:Error)=>{ if (!disposed) setError('Không đọc được Guitar Pro · '+err.message) }
    async function load() {
      const url='/alphatab/alphaTab.min.mjs'
      const alpha:typeof import('@coderline/alphatab') = await import(/* @vite-ignore */ url)
      const bytes=new Uint8Array(await file.arrayBuffer())
      if (disposed) return
      const player=api.current=new alpha.AlphaTabApi(root.current!,{
        core:{fontDirectory:'/alphatab/font/'},
        display:{staveProfile:alpha.StaveProfile.ScoreTab},
        player:{playerMode:alpha.PlayerMode.EnabledSynthesizer,soundFont:'/alphatab/default.sf3',
          scrollElement:root.current!.parentElement!,enableCursor:true,enableUserInteraction:true}
      })
      player.error.on(fail)
      player.soundFontLoadFailed.on(fail)
      player.scoreLoaded.on(score=>setTracks(score.tracks.map(t=>t.name)))
      player.playerReady.on(()=>setReady(true))
      player.playerStateChanged.on(e=>setPlaying(e.state===alpha.synth.PlayerState.Playing))
      if (!player.load(bytes,[0])) throw new Error('Định dạng không được hỗ trợ')
    }
    load().catch(fail)
    return ()=>{ disposed=true; api.current?.destroy(); api.current=null }
  },[file])
  return <main className="guitar">
    <header>
      <button onClick={close} data-tooltip aria-label="Về phòng nhạc"><ArrowLeft/>Sheet2Midi</button>
      {progress}
      <strong><Filename name={file.name}/></strong>
      {tracks.length>1 && <SelectDropdown aria-label="Bè Guitar Pro" value={index} onChange={e=>{
        const next=+e.target.value
        select(next)
        const player=api.current!
        player.renderTracks([player.score!.tracks[next]])
      }}>{tracks.map((name,i)=><option key={i} value={i}>{name || i+1}</option>)}</SelectDropdown>}
    </header>
    <div className="tabScroll"><div ref={root}/></div>
    {error && <div className="status" role="alert">{error}</div>}
    <footer>
      <button className="play" data-tooltip aria-label={playing?'Tạm dừng':'Phát'} disabled={!ready} onClick={()=>api.current?.playPause()}>
        {playing?<Pause/>:<Play/>}
      </button>
      <button data-tooltip aria-label="Dừng" disabled={!ready} onClick={()=>api.current?.stop()}><Square/></button>
      <span>{ready?'AlphaSynth':'Đang mở Guitar Pro…'}</span>
      <a href="/alphatab/LICENSE.txt" target="_blank" rel="noreferrer">alphaTab · Daniel Kuschny · MPL-2.0</a>
    </footer>
  </main>
}
