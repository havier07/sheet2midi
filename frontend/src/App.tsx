import { apiBase } from './apiBase.ts'
import { useEffect, useMemo, useRef, useState } from 'react'
import HitlSplitEditor from './components/HitlSplitEditor'
import JobProgressPanel from "./components/JobProgressPanel"
import { Sheet2MidiClient, type ExportFormat } from './sdk/sheet2midiClient'
import { printScore } from './printScore'
import { Pencil, FileUp, Check, ChevronDown, Download, FileMusic, LoaderCircle, Maximize,
  Guitar, MicVocal, Minus, Pause, Piano, Play, Plus, Repeat2, SkipBack, SlidersHorizontal, Square, Volume2 } from 'lucide-react'
import { AudioClockMaster } from './player/AudioClockMaster'
import { SpessaEngine } from './player/SpessaEngine'
import { clamp, loadScore, type Score } from './player/score'
import { localFont } from './player/SoundFontProvider'
import CleanSheetView from './components/CleanSheetView'
import KaraokeBar from './components/KaraokeBar'
import Settings from './components/Settings'
import PianoRollCanvas from './components/PianoRollCanvas'
import GuitarProViewer, { accepts, extensions } from './components/GuitarProViewer'
import EmbedPlayer, { EmbedControls, send } from './components/EmbedPlayer'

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
  if (/^\/embed\/?$/.test(location.pathname))
    return <EmbedPlayer>{id=><Player key={id} id={id}/>}</EmbedPlayer>
  return <Library/>
}

type Loaded={name:string;ctx?:AudioContext;key:string;formats?:ExportFormat[]}

function saveBlob(blob:Blob,name:string) {
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob)
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}

function Library() {
  const [id,setId] = useState('study')
  const [revision,bump]=useState(0)
  const [upload,setUpload]=useState<File[]>()
  const [loaded,setLoaded]=useState<Loaded>()
  const [gp,setGp]=useState<File>()
  const [drag,setDrag]=useState(false)
  const input=useRef<HTMLInputElement>(null)
  function read(file?:File) {
    if (file && accepts(file)) setGp(file)
  }
  return <div onDragOver={e=>{
    if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDrag(true) }
  }} onDragLeave={e=>{if (!e.relatedTarget) setDrag(false)}} onDrop={e=>{
    e.preventDefault()
    setDrag(false)
    const files=Array.from(e.dataTransfer.files)
    if(files.length===1 && accepts(files[0])) read(files[0])
    else if(files.length) setUpload(files)
  }}>
    <input hidden type="file" accept={extensions} ref={input} onChange={e=>{read(e.target.files?.[0]);e.target.value=''}}/>
    {drag && <div className="drop">Thả bản nhạc hoặc các trang ảnh</div>}
    {upload && <JobProgressPanel initial={upload} apiKey={loaded?.key??''}
      close={()=>setUpload(undefined)} ready={(job,name,ctx,key,formats)=>{
        setUpload(undefined);setGp(undefined);setLoaded({name,ctx,key,formats});setId(job);bump(n=>n+1)
      }}/>}
    {gp ? <GuitarProViewer key={gp.name+gp.lastModified+gp.size} file={gp} close={()=>setGp(undefined)}/>
      : <Player id={id} key={id+revision} select={setId}
        openJob={()=>setUpload([])} loaded={pieces[id]?undefined:loaded} openGp={()=>input.current?.click()}/>}
  </div>
}

type LibraryProps={select?:(id:string)=>void;openGp?:()=>void;openJob?:()=>void;loaded?:Loaded}
function Player({id,select,openGp,openJob,loaded}:LibraryProps & {id:string}) {
  const [score,setScore] = useState<Score>()
  const [error,setError] = useState('')
  useEffect(()=>{
    const controller = new AbortController()
    loadScore(id,controller.signal,loaded?.key).then(setScore).catch(e=>{
      if (!controller.signal.aborted) {
        void loaded?.ctx?.close()
        setError(String(e))
        if (!select) send('error',id,{message:String(e)})
      }
    })
    return ()=>controller.abort()
  },[id,select,loaded])
  if (error) return <><Status text={error}/>{select && <button onClick={()=>select('study')}>Về thư viện</button>}</>
  if (!score || score.id!==id) return <Status loading text="Đang mở bản nhạc…"/>
  return <Studio score={score} select={select} openGp={openGp} openJob={openJob} loaded={loaded}/>
}

function Studio({score:initial,select,openGp,openJob,loaded}:LibraryProps & {score:Score}) {
  const [score,setScore]=useState(initial)
  const [editing,setEditing]=useState(false)
  const [saving,setSaving]=useState(false)
  const [roll,showRoll]=useState(!!select)
  const [,refresh] = useState(0)
  const engine = useMemo(()=>new SpessaEngine(initial,()=>refresh(n=>n+1),localFont,loaded?.ctx),[initial])
  const clock = useMemo(()=>new AudioClockMaster(score.sync,score.tracks),[score])
  const [zoom,setZoom] = useState(100)
  const [pages,setPages] = useState('')
  const [svg,setSvg]=useState<string>()
  const [panel,setPanel] = useState('')
  const [exiting,setExiting] = useState(false)
  function open(next:string) {
    if (!next && panel && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setExiting(true)
      return
    }
    setExiting(false)
    setPanel(next)
  }
  useEffect(()=>{
    if (!exiting) return
    const timer=setTimeout(()=>{setPanel('');setExiting(false)},125)
    return ()=>clearTimeout(timer)
  },[exiting])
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
        if (fps.current) fps.current.textContent = Math.round(1000*frames/(now-start))+' FPS'
        frames = 0
        start = now
      }
      if (now-last<32) return
      last = now
      const t = engine.counting ? time : clamp(time,0,duration)
      const label = timestamp(t)
      // A scheduled audio frame can land between replacing the score's
      // controls and the effect cleanup that stops the old clock.
      const output = current.current, input = slider.current
      if (!output || !input) return
      if (output.value !== label) output.value = label
      const value = String(Math.max(0,Math.round(t)))
      if (input.value !== value || input.dataset.last !== value) {
        input.value = input.dataset.last = value
        input.style.setProperty('--progress',100*+value/Math.max(1,duration)+'%')
      }
      if (peak.current) peak.current.value = engine.playing ? engine.level() : 0
      if (countdown.current) countdown.current.textContent = 'Đếm vào  '+(t/1000).toFixed(1)+' s'
    })
    return stop
  },[engine,clock,score,duration])

  useEffect(()=>()=>engine.destroy(),[engine])

  const started=useRef(false)
  useEffect(()=>{
    if(loaded && !font && !sheet && !error && !started.current) {
      started.current=true
      if(loaded.ctx?.state==='running' && !engine.playing && !loading) void toggle()
      else if(!engine.playing && !loading) setError('Bấm Phát để bật âm thanh.')
    }
  },[loaded,font,sheet,error,engine])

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
      if (document.querySelector('dialog[open]')) return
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
      saveBlob(blob,baseName+'.wav')
    } catch(e) { setError('Không thể xuất WAV · '+String(e)) }
    finally { setRendering(false) }
  }
  const baseName=loaded?loaded.name.replace(/\.[^.]+$/,'') || 'sheet':pieces[score.id]??score.id
  const heading=useMemo(()=>{
    if(!loaded) return {title:baseName,composer:''}
    const doc=new DOMParser().parseFromString(score.mei,'application/xml')
    const stmt=doc.querySelector('meiHead titleStmt')
    const name=stmt?.querySelector('title')?.textContent?.trim()
    const composer=stmt?.querySelector('persName[role="composer"], composer')?.textContent?.trim()
    return {title:(name || baseName.replace(/_+/g,' ')).normalize('NFC'),
      composer:composer?.normalize('NFC') || ''}
  },[score.mei,loaded,baseName])
  const {title,composer}=heading
  const [exporting,setExporting]=useState(false)
  async function exportScore(format:ExportFormat) {
    if(!loaded) return
    setExporting(true);setError('')
    try {
      const {blob}=await new Sheet2MidiClient(apiBase,loaded.key).exportScore(score.id,format)
      // A cached job may have been submitted under a different filename.
      const suffix=format==='midi'?'.mid':format==='expressive-midi'?'_expressive.mid':'.'+format
      saveBlob(blob,baseName+suffix)
      open('')
    } catch(e) {setError('Không tải được tệp · '+String(e))}
    finally {setExporting(false)}
  }
  async function authorizedDownload(e:React.MouseEvent<HTMLAnchorElement>) {
    if(!loaded?.key) return
    e.preventDefault()
    const url=e.currentTarget.href
    try {
      const res=await fetch(url,{headers:{'X-API-Key':loaded.key}})
      if(!res.ok) throw new Error(String(res.status))
      saveBlob(await res.blob(),url.split('/').at(-1)!)
    } catch(e) {setError('Không tải được tệp · '+String(e))}
  }
  const menu = (name:string) => open(panel===name && !exiting?'':name)
  const message = error || sheet || (font ? 'Đang nạp SoundFont…' : loading ? 'Đang khởi tạo âm thanh…' : rendering ? 'Đang kết xuất WAV…':'')
  return <main className={select?'studio':'embed'} data-closing={exiting}
    onPointerDown={e=>{if (!(e.target as Element).closest('.popup,[aria-expanded]')) open('')}}>
    {!select && <EmbedControls engine={engine} clock={clock} play={toggle} error={error}/>}
    {select && <header>
      <div className="brand"><img src="/favicon.svg" width="30" height="30" alt=""/><strong>Sheet2Midi</strong></div>
      <div className="picker">
        <button aria-expanded={panel==='pieces'} onClick={()=>menu('pieces')} title="Chọn bản nhạc">
          <FileMusic size={17}/><span>{title}</span><ChevronDown size={15}/>
        </button>
        {panel==='pieces' && <section className="popup library">
          <h2>Bản nhạc</h2>
          {Object.entries(pieces).map(([id,label])=><button key={id} onClick={()=>{open(''); select(id)}}>
            <small>{id==='study'?'♫':id}</small>{label}{id===score.id && <Check/>}</button>)}
        </section>}
      </div>
      <button className="openJob" title="Nhập bản nhạc" onClick={openJob}><FileUp/></button>
      <button className="openGp" title="Mở hoặc thả tệp Guitar Pro" onClick={openGp}><Guitar/><span>Guitar Pro</span></button>
      {loaded && !!score.meta.editor?.length && <button title="Sửa bản nhạc" className="editScore"
        aria-pressed={editing} disabled={saving || loading} onClick={()=>{
          if(!editing) engine.pause()
          setEditing(!editing)
        }}><Pencil/><span>Sửa</span></button>}
      <div className="zoom">
        <button title="Thu nhỏ" disabled={zoom<=60} onClick={()=>setZoom(zoom-10)}><Minus/></button>
        <button title="Khôi phục 100%" onClick={()=>setZoom(100)}>{zoom}%</button>
        <button title="Phóng to" disabled={zoom>=160} onClick={()=>setZoom(zoom+10)}><Plus/></button>
        <button title="Vừa chiều rộng" onClick={()=>setZoom(100)}><Maximize/></button>
      </div>
      <div className="right">
        <span className="pagesLabel">Trang {pages}</span>
        <span className="fps" ref={fps}>— FPS</span>
        <button className="download" title="Tải về" aria-expanded={panel==='export'} onClick={()=>menu('export')}>
          <Download/><span>Tải về</span><ChevronDown size={14}/>
        </button>
        {panel==='export' && <section className="popup export">
          <h2>Tải về</h2>
          {loaded ? <>
            <button disabled={exporting} onClick={()=>exportScore('expressive-midi')}>MIDI · Expressive</button>
            <button disabled={exporting} onClick={()=>exportScore('midi')}>MIDI · Quantized</button>
          </> : <>
            <a download href={score.base+'output.mid'}>MIDI · Expressive</a>
            <a download href={score.base+'output_strict.mid'}>MIDI · Quantized</a>
          </>}
          <button onClick={download} disabled={rendering}>WAV · Bản gốc</button>
          <h2>Bản nhạc</h2>
          <button disabled={exporting} onClick={async()=>{
            open('');setExporting(true);setError('')
            try {await printScore(score.mei,title,composer)}
            catch(e) {setError('Không thể in PDF · '+String(e))}
            finally {setExporting(false)}
          }}>.pdf (Bản in Clean Sheet)</button>
          {loaded && <>
            <button disabled={exporting} onClick={()=>exportScore('mxl')}>MusicXML nén · .mxl</button>
            <button disabled={exporting} onClick={()=>exportScore('musicxml')}>MusicXML · .musicxml</button>
            <button disabled={exporting} onClick={()=>exportScore('mei')}>MEI · .mei</button>
            {loaded.formats?.includes('mscz') &&
              <button disabled={exporting} onClick={()=>exportScore('mscz')}>MuseScore · .mscz</button>}
          </>}
          {!loaded && <a download href={score.base+'output.mei'}>MEI · .mei</a>}
          <button disabled={!svg} onClick={()=>{
            if(svg) saveBlob(new Blob([svg],{type:'image/svg+xml;charset=utf-8'}),
              baseName+(pages.endsWith(' / 1')?'':'-trang-'+parseInt(pages))+'.svg')
            open('')
          }}>SVG · Trang {pages}</button>
          <h2>Từng bè MIDI</h2>
          {score.meta.stems.map((name,i)=><a key={i} download onClick={authorizedDownload}
            href={score.base+'stems/track_'+String(i+1).padStart(3,'0')+'.mid'}>{i+1} · {name}</a>)}
        </section>}
      </div>
    </header>}
    {editing && loaded ? <HitlSplitEditor score={score} apiKey={loaded.key} saving={setSaving}
      listen={(id,delta)=>engine.previewNote(id,delta)}
      replace={async(next,id)=>{
        try {await engine.replaceScore(next,id)}
        finally {setScore(next)}
      }}>
      {(view,selection,edit)=><CleanSheetView score={view} title={title} composer={composer} clock={clock} zoom={zoom}
        selection={selection} edit={edit} report={setSheet} pageChange={setPages}
        pageSvg={setSvg} seek={t=>engine.seek(t)}/>}
    </HitlSplitEditor> : <CleanSheetView score={score} title={title} composer={composer} clock={clock} zoom={zoom}
      report={setSheet} pageChange={setPages} pageSvg={setSvg} seek={t=>engine.seek(t)}/>}
    {roll && !editing && <PianoRollCanvas engine={engine} clock={clock}/>}
    {message && <Status text={message} loading={!error && message.startsWith('Đang')}/>}
    {engine.counting && <span className="status" ref={countdown}/>}
    {karaoke && !editing && <KaraokeBar clock={clock} sync={score.sync} seek={ms=>engine.seek(ms)}/>}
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
        <label className="master" title="Master Volume"><Volume2/>
          <input type="range" aria-label="Master Volume" min={0} max={250} value={Math.round(mix.volume*100)}
            style={{'--progress':mix.volume*40+'%'} as React.CSSProperties}
            onChange={e=>engine.configure({volume:+e.target.value/100})}/>
          <output>{Math.round(mix.volume*100)}%</output>
        </label>
        <label className="speed"><select title="Tốc độ" value={mix.speed} disabled={engine.counting}
          onChange={e=>engine.configure({speed:+e.target.value})}>
          {[.25,.5,.75,.9,1,1.1,1.25,1.5,1.75,2].map(n=><option key={n} value={n}>{n}×</option>)}
        </select><ChevronDown size={14}/></label>
        <button title="Piano Roll" disabled={editing} aria-pressed={roll} onClick={()=>showRoll(!roll)}><Piano/><span>Piano Roll</span></button>
        <button title={score.sync.lyrics.length?'Karaoke':'Bản nhạc không có lời'} aria-pressed={karaoke}
          disabled={editing || !score.sync.lyrics.length} onClick={()=>setKaraoke(!karaoke)}><MicVocal/><span>Karaoke</span></button>
        <button title="Tùy chỉnh" className="tune" aria-expanded={panel==='settings'} onClick={()=>menu('settings')}><SlidersHorizontal/></button>
      </div>
      {panel==='settings' && <Settings engine={engine} clock={clock} close={()=>open('')}/>}
    </footer>
  </main>
}
