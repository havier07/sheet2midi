import { useEffect, useMemo, useRef, useState } from 'react'
import { AudioLines, Check, ChevronDown, Download, FileMusic, LoaderCircle, Maximize,
  MicVocal, Minus, Pause, Play, Plus, Repeat2, SkipBack, SlidersHorizontal, Square } from 'lucide-react'
import { AudioClockMaster } from './player/AudioClockMaster'
import { SpessaEngine } from './player/SpessaEngine'
import { clamp, loadScore, type Score } from './player/score'
import { localFont } from './player/SoundFontProvider'
import CleanSheetView from './components/CleanSheetView'
import KaraokeBar from './components/KaraokeBar'
import Settings from './components/Settings'

const pieces: Record<string,string> = {
  study:'Mưa mùa hạ', g01:'Piano hai khuông', g02:'Ô lấy đà', g03:'Hai lời và nốt nối',
  g04:'Sáo · Largo', g05:'Hòa tấu 18 bè', g06:'Dây và bộ gõ', g07:'Lời ca đa ngữ',
  g08:'Piano và pedal', g09:'Chuyển nhạc cụ', g10:'Liên âm phức hợp', long:'Bài tập 160 ô nhịp',
}
const pad = (v: number) => String(v).padStart(2,'0')
function timestamp(ms: number) {
  const seconds = Math.floor(Math.abs(ms)/1000)
  return (ms<0?'−':'') + pad(Math.floor(seconds/60)) + ':' + pad(seconds%60)
}
function Status({text,loading=false}: {text:string; loading?:boolean}) {
  return <div role="status" className="status">{loading && <LoaderCircle className="spin"/>}{text}</div>
}

export default function App() {
  const [id,setId] = useState('study')
  const [score,setScore] = useState<Score>()
  const [error,setError] = useState('')
  useEffect(()=>{
    const controller = new AbortController()
    loadScore(id,controller.signal).then(setScore).catch(e=>{if (!controller.signal.aborted) setError(String(e))})
    return ()=>controller.abort()
  },[id])
  if (error) return <Status text={error}/>
  if (!score || score.id!==id) return <Status loading text="Đang mở bản nhạc…"/>
  return <Studio key={id} score={score} select={setId}/>
}

function Studio({score,select}: {score:Score; select:(id:string)=>void}) {
  const [,refresh] = useState(0)
  const engine = useMemo(()=>new SpessaEngine(score,()=>refresh(n=>n+1)),[score])
  const clock = useMemo(()=>new AudioClockMaster(score.sync,score.tracks),[score])
  const [zoom,setZoom] = useState(100)
  const [pages,setPages] = useState('')
  const [panel,open] = useState('')
  const [karaoke,setKaraoke] = useState(!!score.sync.lyrics.length)
  const [sheet,setSheet] = useState('Đang nạp Verovio WASM…')
  const [loading,setLoading] = useState(false)
  const [font,setFont] = useState(true)
  const [error,setError] = useState('')
  const [rendering,setRendering] = useState(false)
  const fps = useRef<HTMLSpanElement>(null)
  const peak = useRef<HTMLMeterElement>(null)
  const current = useRef<HTMLOutputElement>(null)
  const slider = useRef<HTMLInputElement>(null)
  const countdown = useRef<HTMLSpanElement>(null)
  const {mix} = engine
  const {duration} = score.timing

  useEffect(()=>{
    let start = performance.now(), frames = 0, last = 0
    localFont.load(score.tracks.map(t=>t.program)).catch(e=>setError(String(e))).finally(()=>setFont(false))
    const stop = clock.run(engine.read,(time,now)=>{
      frames++
      if (now-start >= 1000) {
        fps.current!.textContent = Math.round(1000*frames/(now-start))+' FPS'
        frames = 0
        start = now
      }
      if (now-last<32) return
      last = now
      const t = engine.counting ? time : clamp(time,0,duration)
      const label = timestamp(t)
      if (current.current!.value !== label) current.current!.value = label
      const value = String(Math.max(0,Math.round(t)))
      const input = slider.current!
      if (input.value !== value || input.dataset.last !== value) {
        input.value = input.dataset.last = value
        input.style.setProperty('--progress',100*+value/duration+'%')
      }
      if (peak.current) peak.current.value = engine.playing ? engine.level() : 0
      if (countdown.current) countdown.current.textContent = 'Đếm vào  '+(t/1000).toFixed(1)+' s'
    })
    return ()=>{stop();engine.destroy()}
  },[engine,clock,score,duration])

  async function toggle() {
    if (engine.playing) { engine.pause(); return }
    if (loading) return
    setError('')
    setLoading(true)
    try { await engine.playFromGesture() }
    catch(e) { setError('Không thể phát · '+String(e)) }
    finally { setLoading(false) }
  }
  useEffect(()=>{
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape') open('')
      if (event.code !== 'Space' || event.repeat || (event.target as Element).closest('button,input,select,a')) return
      event.preventDefault()
      void toggle()
    }
    window.addEventListener('keydown',keyboard)
    return ()=>window.removeEventListener('keydown',keyboard)
  })
  async function download() {
    open('')
    setRendering(true)
    setError('')
    try {
      const blob = await engine.wav()
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = pieces[score.id]+'.wav'
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    } catch(e) { setError('Không thể xuất WAV · '+String(e)) }
    finally { setRendering(false) }
  }
  const menu = (name:string) => open(panel===name?'':name)
  const message = error || sheet || (font ? 'Đang nạp SoundFont…' : loading ? 'Đang khởi tạo âm thanh…' : rendering ? 'Đang kết xuất WAV…':'')
  return <main onPointerDown={e=>{if (!(e.target as Element).closest('.popup,[aria-expanded]')) open('')}}>
    <header>
      <div className="brand"><AudioLines size={25} strokeWidth={2.5}/><strong>Sheet2Midi</strong></div>
      <div className="picker">
        <button aria-expanded={panel==='pieces'} onClick={()=>menu('pieces')} title="Chọn bản nhạc">
          <FileMusic size={17}/><span>{pieces[score.id]}</span><ChevronDown size={15}/>
        </button>
        {panel==='pieces' && <section className="popup library">
          <h2>Bản nhạc</h2>
          {Object.entries(pieces).map(([id,label])=><button key={id} onClick={()=>{open(''); select(id)}}>
            <small>{id==='study'?'♫':id}</small>{label}{id===score.id && <Check/>}</button>)}
        </section>}
      </div>
      <div className="zoom">
        <button title="Thu nhỏ" disabled={zoom<=60} onClick={()=>setZoom(zoom-10)}><Minus/></button>
        <button title="Khôi phục 100%" onClick={()=>setZoom(100)}>{zoom}%</button>
        <button title="Phóng to" disabled={zoom>=160} onClick={()=>setZoom(zoom+10)}><Plus/></button>
        <button title="Vừa chiều rộng" onClick={()=>setZoom(100)}><Maximize/></button>
      </div>
      <div className="right">
        <span className="pagesLabel">Trang {pages}</span>
        <span className="fps" ref={fps}>— FPS</span>
        <button className="download" title="Tải xuống" aria-expanded={panel==='export'} onClick={()=>menu('export')}>
          <Download/><span>Tải xuống</span><ChevronDown size={14}/>
        </button>
        {panel==='export' && <section className="popup export">
          <h2>Tải xuống</h2>
          <a download href={score.base+'output.mid'}>MIDI · Expressive</a>
          <a download href={score.base+'output_strict.mid'}>MIDI · Quantized</a>
          <button onClick={download} disabled={rendering}>WAV · Bản gốc</button>
          <h2>Từng bè MIDI</h2>
          {score.meta.stems.map((name,i)=><a key={i} download
            href={score.base+'stems/track_'+String(i+1).padStart(3,'0')+'.mid'}>{i+1} · {name}</a>)}
        </section>}
      </div>
    </header>
    <CleanSheetView score={score} title={pieces[score.id]} clock={clock} zoom={zoom}
      report={setSheet} pageChange={setPages} seek={t=>engine.seek(t)}/>
    {message && <Status text={message} loading={!error && message.startsWith('Đang')}/>}
    {engine.counting && <span className="status" ref={countdown}/>}
    {karaoke && <KaraokeBar clock={clock} sync={score.sync}/>}
    <footer>
      <div className="controls">
        <button title="Về đầu" onClick={()=>engine.seek(engine.start)}><SkipBack fill="currentColor"/></button>
        <button className="play" title={engine.playing?'Tạm dừng':'Phát'} disabled={loading}
          onClick={toggle}>{loading?<LoaderCircle className="spin"/>:engine.playing?<Pause fill="currentColor"/>:<Play fill="currentColor"/>}</button>
        <button title="Dừng" disabled={loading} onClick={()=>engine.stop()}><Square fill="currentColor" size={15}/></button>
        <button title="Lặp A–B" aria-pressed={mix.loop} onClick={()=>engine.configure({loop:!mix.loop})}><Repeat2/></button>
      </div>
      <div className="scrubber">
        <output ref={current}>00:00</output>
        <input type="range" aria-label="Tua bản nhạc" min={0} max={Math.ceil(duration)} step={1} defaultValue={0}
          ref={slider} onInput={e=>engine.seek(+e.currentTarget.value)}/>
        <span>{timestamp(duration)}</span>
      </div>
      <div className="tools">
        <meter ref={peak} min="0" max="1" title="Mức âm thanh"/>
        <label className="speed"><select title="Tốc độ" value={mix.speed} disabled={engine.counting}
          onChange={e=>engine.configure({speed:+e.target.value})}>
          {[.25,.5,.75,.9,1,1.1,1.25,1.5,1.75,2].map(n=><option key={n} value={n}>{n}×</option>)}
        </select><ChevronDown size={14}/></label>
        <button title={score.sync.lyrics.length?'Karaoke':'Bản nhạc không có lời'} aria-pressed={karaoke}
          disabled={!score.sync.lyrics.length} onClick={()=>setKaraoke(!karaoke)}><MicVocal/><span>Karaoke</span></button>
        <button title="Tùy chỉnh" className="tune" aria-expanded={panel==='settings'} onClick={()=>menu('settings')}><SlidersHorizontal/></button>
      </div>
      {panel==='settings' && <Settings engine={engine} clock={clock} close={()=>open('')}/>}
    </footer>
  </main>
}
