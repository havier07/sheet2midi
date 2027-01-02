import { useDimension,useRoll } from './preferences'
import { Filename } from './components/Filename'
import { ScoreLibrary, type Saved } from './components/ScoreLibrary'
import { AnimatedPopover, AnimatedModal } from './components/Motion'
import { usePresence } from './components/usePresence'
import SpeedPopover from './components/SpeedPopover'
import {speedStep} from './player/speed'
import {FullscreenButton} from './components/FullscreenButton'
import { apiBase } from './apiBase.ts'
import { useContext, useEffect, useMemo, useRef, useState } from 'react'
import HitlSplitEditor, { DraftGuard, type Guard } from './components/HitlSplitEditor'
import {ImportButton,ImportToast} from './components/ImportButton'
import JobProgressPanel,{type ImportState} from "./components/JobProgressPanel"
import { Sheet2MidiClient, type ExportFormat } from './sdk/sheet2midiClient'
import { printScore } from './printScore'
import { Pencil, ChevronDown, Download, FileMusic, LoaderCircle,
  Guitar, MicVocal, Minus, Pause, Piano, Play, Plus, Repeat2, SkipBack, SlidersHorizontal, Square, Volume2 } from 'lucide-react'
import { AudioClockMaster } from './player/AudioClockMaster'
import { SpessaEngine } from './player/SpessaEngine'
import { clamp, upper, loadScore, type Score } from './player/score'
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
const shortcuts=[
  ['+ / −','Phóng to hoặc thu nhỏ khuông'],['Space','Phát hoặc tạm dừng'],['0 – 9','Tua đến 0 – 90%'],['← / →','Lùi hoặc tiến 5 giây'],
  ['Shift + ← / →','Ô nhịp trước hoặc sau'],['M','Tắt hoặc bật tiếng'],['↑ / ↓','Âm lượng ±10%'],
  ['[ / ]','Giảm hoặc tăng tốc độ'],['P','Ẩn hoặc hiện Piano Roll'],['F','Theo con trỏ'],['F11','Toàn màn hình'],['?','Phím tắt']
]
const pad = (v: number) => String(v).padStart(2,'0')
function timestamp(ms: number) {
  const seconds = Math.floor(Math.abs(ms)/1000)
  return (ms<0?'−':'') + pad(Math.floor(seconds/60)) + ':' + pad(seconds%60)
}
function Status({text,loading=false,motion}: {text:string; loading?:boolean; motion?:React.HTMLAttributes<HTMLDivElement>}) {
  return <AnimatedPopover {...motion} role="status" className="status">{loading && <LoaderCircle className="spin"/>}{text}</AnimatedPopover>
}

export default function App() {
  if (/^\/embed\/?$/.test(location.pathname))
    return <EmbedPlayer>{id=><Player key={id} id={id}/>}</EmbedPlayer>
  return <Library/>
}

type Loaded={title?:string;name:string;ctx?:AudioContext;key:string;formats?:ExportFormat[]}

function saveBlob(blob:Blob,name:string) {
  const a=document.createElement('a')
  a.href=URL.createObjectURL(blob)
  a.download=name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}

function Library() {
  const guard=useRef<Guard>(action=>action())
  const [id,setId] = useState('study')
  const [revision,bump]=useState(0)
  const [upload,showUpload]=useState<{files:File[];key:number}>()
  const uploadId=useRef(0)
  const setUpload=(files?:File[])=>showUpload(files && {files,key:++uploadId.current})
  const [hidden,setHidden]=useState(false)
  const minimized=useRef(false)
  const [progress,report]=useState<ImportState>()
  const [done,setDone]=useState<Loaded & {job:string}>()
  const [toast,showToast]=useState(false)
  const modal=usePresence(hidden?undefined:upload)
  const active=upload??modal.content
  function background(value:boolean) {
    minimized.current=value
    setHidden(value)
    showToast(value)
  }
  function launch(result:Loaded & {job:string}) {
    setUpload(undefined)
    setDone(undefined)
    report(undefined)
    background(false)
    setGp(undefined)
    setLoaded(result)
    setId(result.job)
    bump(n=>n+1)
  }
  function openImport() {
    if(done) guard.current(()=>{
      let ctx:AudioContext|undefined
      try {ctx=new AudioContext({latencyHint:'interactive'});void ctx.resume().catch(()=>{})}
      catch { /* The user can start playback manually. */ }
      launch({...done,ctx})
    })
    else if(upload) background(false)
    else guard.current(()=>setUpload([]))
  }
  const pill=<ImportButton state={hidden?progress:undefined} open={openImport}/>
  const [loaded,setLoaded]=useState<Loaded>()
  const [gp,setGp]=useState<File>()
  const [drag,setDrag]=useState(false)
  const dropped=usePresence(drag)
  const input=useRef<HTMLInputElement>(null)
  function read(file?:File) {
    if (file && accepts(file)) setGp(file)
  }
  return <DraftGuard.Provider value={guard}><div onDragOver={e=>{
    if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDrag(true) }
  }} onDragLeave={e=>{if (!e.relatedTarget) setDrag(false)}} onDrop={e=>{
    e.preventDefault()
    setDrag(false)
    const files=Array.from(e.dataTransfer.files)
    if(upload) {openImport();return}
    if(files.length) guard.current(()=>{
      if(files.length===1 && accepts(files[0])) read(files[0])
      else {setDone(undefined);report(undefined);background(false);setUpload(files)}
    })
  }}>
    <input hidden type="file" accept={extensions} ref={input} onChange={e=>{read(e.target.files?.[0]);e.target.value=''}}/>
    {dropped.content && <div className="drop" {...dropped.props}>Thả bản nhạc hoặc các trang ảnh</div>}
    {active && <JobProgressPanel key={active.key} motion={modal.props} visible={!!modal.content}
      initial={active.files} apiKey={loaded?.key??''} report={report} minimize={()=>background(true)}
      close={()=>{setUpload(undefined);report(undefined);background(false)}} ready={(job,name,ctx,key,formats)=>{
        const result={job,name,key,formats}
        const foreground=!minimized.current
        setUpload(undefined)
        setDone(result)
        background(true)
        report({phase:'done',message:'Đã chuyển đổi '+name})
        if(foreground) guard.current(()=>launch({...result,ctx}))
        else void ctx?.close()
      }}/>}
    <ImportToast state={toast && hidden && progress?.phase!=='running'?progress:undefined}
      open={openImport} hide={()=>showToast(false)}/>
    {gp ? <GuitarProViewer progress={hidden?pill:null} key={gp.name+gp.lastModified+gp.size} file={gp} close={()=>setGp(undefined)}/>
      : !id ? <main className="emptyLibrary">
        <FileMusic/><h1>Thư viện trống</h1>
        <ImportButton state={hidden?progress:undefined} open={openImport} empty/>
        <button onClick={()=>setId('study')}>Mở bản nhạc mẫu</button>
      </main>
      : <Player id={id} apiKey={loaded?.key??''} openSaved={(s,formats)=>{
        setLoaded({name:s?.filename??'',title:s?.title,key:loaded?.key??'',formats})
        setId(s?.job_id??'')
      }} key={id+revision} select={setId}
        omr={progress?.phase==='running' && progress.event?.stage==='OMR_RECOGNITION'}
        openJob={pill} loaded={pieces[id]?undefined:loaded} openGp={()=>input.current?.click()}/>}
  </div></DraftGuard.Provider>
}

type LibraryProps={omr?:boolean;apiKey?:string;openSaved?:(s?:Saved,formats?:ExportFormat[])=>void;select?:(id:string)=>void;openGp?:()=>void;openJob?:React.ReactNode;loaded?:Loaded}
function Player({id,select,openGp,openJob,loaded,apiKey,openSaved,omr}:LibraryProps & {id:string}) {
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
  return <Studio omr={omr} score={score} apiKey={apiKey} openSaved={openSaved} select={select} openGp={openGp} openJob={openJob} loaded={loaded}/>
}

function Studio({score:initial,select,openGp,openJob,loaded,apiKey='',openSaved,omr}:LibraryProps & {score:Score}) {
  const guard=useContext(DraftGuard)
  const [score,setScore]=useState(initial)
  const [editing,setEditing]=useState(false)
  const [saving,setSaving]=useState(false)
  const [roll,showRoll]=useRoll(!!select)
  const rollPresence=usePresence(roll && !editing,280)
  const [hud,feedback]=useState('')
  const hudTimer=useRef(0)
  const hudPresence=usePresence(hud)
  const [help,setHelp]=useState(false)
  const helpPresence=usePresence(help)
  const badge=useRef<HTMLButtonElement>(null)
  const [barInput,editBar]=useState<string>()
  const [hover,preview]=useState<{x:number;text:string}>()
  const tip=usePresence(hover)
  useEffect(()=>()=>clearTimeout(hudTimer.current),[])
  const [transport,refresh] = useState(0)
  const engine = useMemo(()=>new SpessaEngine(initial,()=>refresh(n=>n+1),localFont,loaded?.ctx),[initial])
  const clock = useMemo(()=>new AudioClockMaster(score.sync,score.tracks),[score])
  const [zoom,setZoom] = useDimension('zoom',100,60,160)
  const [pages,setPages] = useState('')
  const [svg,setSvg]=useState<string>()
  const [panel,open]=useState('')
  const [displayName,rename]=useState(loaded?.title)
  const downloads=usePresence(panel==='export')
  const settings=usePresence(panel==='settings')
  const [pendingPiece,setPendingPiece]=useState('')
  useEffect(()=>{
    if(!pendingPiece) return
    const timer=setTimeout(()=>select?.(pendingPiece),document.documentElement.dataset.motion==='off'?0:150)
    return ()=>clearTimeout(timer)
  },[pendingPiece,select])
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
    let last = 0
    localFont.load(score.tracks.map(t=>t.program)).catch(e=>setError(String(e))).finally(()=>setFont(false))
    engine.clockTime=()=>clock.time
    const stop = clock.run(engine.read,(time,now)=>{
      if (engine.playing && now-last<32) return
      last = now
      const t = engine.counting ? time : clamp(time,0,duration)
      const label = timestamp(t)
      const bars=score.timing.bars
      const bar=bars[Math.max(0,upper(bars,t,b=>b.ms)-1)]
      if(badge.current && bar && badge.current.textContent!=='Ô '+bar.number)
        badge.current.textContent='Ô '+bar.number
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
    return ()=>{engine.clockTime=undefined;stop()}
  },[engine,clock,score,duration])
  useEffect(()=>clock.wake(),[clock,transport])

  useEffect(()=>()=>engine.destroy(),[engine])

  const started=useRef(false)
  useEffect(()=>{
    if(loaded && !loaded.title && !font && !sheet && !error && !started.current) {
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
      if(event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey ||
        event.isComposing || document.querySelector('dialog[open]')) return
      if(event.key==='Escape') {
        if(!document.querySelector('.choices')) open('')
        return
      }
      const target=event.target
      if(target instanceof Element && target.closest('input,select,textarea,[contenteditable],.grip')) return
      const key=event.key.toLowerCase()
      if(['+','=','-'].includes(key) && select) {
        event.preventDefault()
        setZoom(z=>clamp(z+(key==='-'?-10:10),60,160))
        return
      }
      if(editing) return
      if(event.code==='Space' && target instanceof Element && target.closest('button:focus-visible,a:focus-visible')) return
      if(event.repeat && [' ','m','p','?'].includes(key)) return
      const ms=Math.max(0,engine.read().ms)
      const bars=score.timing.bars
      let message=''
      if(/^\d$/.test(key)) {
        const to=duration*Number(key)/10
        engine.seek(to)
        message=(+key*10)+'% · '+timestamp(to)
      } else if(key==='arrowright' || key==='arrowleft') {
        const dir=key==='arrowright'?1:-1
        if(event.shiftKey) {
          const index=clamp(upper(bars,ms,b=>b.ms)-1+dir,0,bars.length-1)
          engine.seek(bars[index].ms)
          message='Ô '+bars[index].number
        } else {
          engine.seek(ms+dir*5000)
          message=dir===1?'⏩ +5s':'⏪ −5s'
        }
      } else if(key==='m' || key==='arrowup' || key==='arrowdown') {
        const volume=key==='m'?(mix.volume?0:mix.resumeVolume):
          clamp(Math.round(mix.volume*100)+(key==='arrowup'?10:-10),0,400)/100
        engine.configure({volume})
        message=volume?'🔊 '+Math.round(volume*100)+'%':'🔇 Tắt tiếng'
      } else if(key==='p') {
        showRoll(!roll)
        message=roll?'Ẩn Piano Roll':'Hiện Piano Roll'
      } else if(key==='f' && roll) {
        window.dispatchEvent(new Event('roll-follow'))
        message='Theo con trỏ'
      } else if((key==='[' || key===']') && !engine.counting) {
        const speed=speedStep(mix.speed,key===']'?1:-1)
        engine.configure({speed})
        message=speed+'×'
      } else if(event.code==='Space') {
        message=engine.playing?'Tạm dừng':'Phát'
        void toggle()
      } else if(key==='?') {open('');setHelp(true)}
      else return
      event.preventDefault()
      clearTimeout(hudTimer.current)
      feedback(message)
      hudTimer.current=window.setTimeout(()=>feedback(''),500)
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
    return {title:(name || loaded.name).normalize('NFC'),
      composer:composer?.normalize('NFC') || ''}
  },[score.mei,loaded,baseName])
  const title=displayName||heading.title, composer=heading.composer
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
  const menu = (name:string) => {
    setPendingPiece('')
    open(panel===name?'':name)
  }
  const message = pendingPiece ? 'Đang mở bản nhạc…' : error || sheet || (font ? 'Đang nạp SoundFont…' : loading ? 'Đang khởi tạo âm thanh…' : rendering ? 'Đang kết xuất WAV…':'')
  const toast=usePresence(message)
  return <main className={select?'studio':'embed'}
    onPointerDown={e=>{if (!(e.target as Element).closest('.popup,button[aria-expanded]')) open('')}}>
    {!select && <EmbedControls engine={engine} clock={clock} play={toggle} error={error}/>}
    {select && <header>
      <div className="brand"><img src="/favicon.svg" width="30" height="30" alt=""/><strong>Sheet2Midi</strong></div>
      <div className="picker">
        <button aria-expanded={panel==='pieces'} onClick={()=>menu('pieces')} data-tooltip aria-label="Chọn bản nhạc" aria-description={title}>
          <FileMusic size={17}/><Filename name={title}/><ChevronDown size={15}/>
        </button>
        {openSaved && <ScoreLibrary apiKey={apiKey} id={score.id} pieces={pieces} visible={panel==='pieces'}
          guard={action=>guard.current(action)}
          choose={key=>{if(key!==score.id) guard.current(()=>setPendingPiece(key));open('')}}
          close={()=>open('')} openSaved={openSaved} rename={rename}/>}
      </div>
      {openJob}
      <button className="openGp" data-tooltip aria-label="Mở hoặc thả tệp Guitar Pro" onClick={()=>openGp && guard.current(openGp)}><Guitar/><span>Guitar Pro</span></button>
      {loaded && !!score.meta.editor?.length && <button data-tooltip aria-label="Sửa bản nhạc" className="editScore"
        aria-pressed={editing} disabled={saving || loading} onClick={()=>{
          if(!editing) {engine.pause();setEditing(true)}
          else guard.current(()=>{engine.stopPreview();setEditing(false)})
        }}><Pencil/><span>Sửa</span></button>}
      <div className="zoom">
        <button data-tooltip aria-label="Thu nhỏ" disabled={zoom<=60} onClick={()=>setZoom(z=>Math.max(60,z-10))}><Minus/></button>
        <button data-tooltip="Vừa chiều rộng / Đặt lại 100%" aria-label="Khôi phục 100%" onClick={()=>setZoom(100)}>{zoom}%</button>
        <button data-tooltip aria-label="Phóng to" disabled={zoom>=160} onClick={()=>setZoom(z=>Math.min(160,z+10))}><Plus/></button>
        <FullscreenButton hint={text=>{
          clearTimeout(hudTimer.current)
          feedback(text)
          hudTimer.current=window.setTimeout(()=>feedback(''),3000)
        }}/>
      </div>
      <div className="right">
        <span className="pagesLabel">Trang {pages}</span>
        <span className="fps" ref={fps} data-tooltip="Nhàn rỗi">0 FPS</span>
        <button className="download" data-tooltip aria-label="Tải về" aria-expanded={panel==='export'} onClick={()=>menu('export')}>
          <Download/><span>Tải về</span><ChevronDown size={14}/>
        </button>
        {downloads.content && <AnimatedPopover {...downloads.props} className="popup export">
          <h2 className="menu-section-label">Âm thanh &amp; MIDI</h2>
          {loaded ? <>
            <button disabled={exporting} onClick={()=>exportScore('expressive-midi')}>MIDI · Expressive</button>
            <button disabled={exporting} onClick={()=>exportScore('midi')}>MIDI · Quantized</button>
          </> : <>
            <a download href={score.base+'output.mid'}>MIDI · Expressive</a>
            <a download href={score.base+'output_strict.mid'}>MIDI · Quantized</a>
          </>}
          <button onClick={download} disabled={rendering}>WAV · Bản gốc</button>
          <h2 className="menu-section-label">Bản nhạc</h2>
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
          <h2 className="menu-section-label">Từng bè MIDI</h2>
          {score.meta.stems.map((name,i)=><a key={i} download onClick={authorizedDownload}
            href={score.base+'stems/track_'+String(i+1).padStart(3,'0')+'.mid'}>{i+1} · {name}</a>)}
        </AnimatedPopover>}
      </div>
    </header>}
    {editing && loaded ? <HitlSplitEditor score={score} apiKey={loaded.key} saving={setSaving}
      listen={value=>void engine.preview(value).catch(e=>setError('Không thể nghe thử · '+String(e)))}
      replace={async next=>{
        try {await engine.replaceScore(next)}
        catch(e) {setError('Đã lưu bản nhạc. Không thể nạp âm thanh · '+String(e))}
        finally {setScore(next)}
      }}>
      {(view,controls)=><CleanSheetView score={view} title={title} composer={composer} clock={clock} zoom={zoom}
        {...controls} report={setSheet} pageChange={setPages}
        pageSvg={setSvg} seek={t=>engine.seek(t)}/>}
    </HitlSplitEditor> : <CleanSheetView score={score} title={title} composer={composer} clock={clock} zoom={zoom}
      report={setSheet} pageChange={setPages} pageSvg={setSvg} seek={t=>engine.seek(t)}/>}
    {!editing && <div className="rollDock">
      <button className="fold" data-tooltip aria-label={roll?'Ẩn Piano Roll':'Hiện Piano Roll'} aria-expanded={roll}
        onClick={()=>showRoll(!roll)}><ChevronDown/></button>
      {rollPresence.content && <div className="rollSlide" {...rollPresence.props}>
        <div><PianoRollCanvas engine={engine} clock={clock} open={roll} omr={omr} fps={fps} onError={setError}/></div>
      </div>}
    </div>}
    {hudPresence.content && <AnimatedPopover className="hud" role="status" {...hudPresence.props}>
      {hudPresence.content}</AnimatedPopover>}
    {helpPresence.content && <AnimatedModal className="jobPanel help" aria-label="Phím tắt" {...helpPresence.props}
      onCancel={e=>{e.preventDefault();setHelp(false)}}>
      <div className="row"><h2>Phím tắt</h2><button onClick={()=>setHelp(false)}>Đóng</button></div>
      {shortcuts.map(([key,label])=><div className="row" key={key}><kbd>{key}</kbd>{label}</div>)}
    </AnimatedModal>}
    {toast.content && <Status motion={toast.props} text={toast.content} loading={!error && toast.content.startsWith('Đang')}/>}
    {engine.counting && <span className="status" ref={countdown}/>}
    {karaoke && !editing && <KaraokeBar clock={clock} sync={score.sync} seek={ms=>engine.seek(ms)}/>}
    <footer>
      <div className="controls">
        <button data-tooltip aria-label="Về đầu" onClick={()=>engine.seek(engine.start)}><SkipBack fill="currentColor"/></button>
        <button className="play" data-tooltip aria-label={engine.playing?'Tạm dừng':'Phát'} disabled={loading}
          onClick={toggle}>{loading?<LoaderCircle className="spin"/>:engine.playing?<Pause fill="currentColor"/>:<Play fill="currentColor"/>}</button>
        <button data-tooltip aria-label="Dừng" disabled={loading} onClick={()=>engine.stop()}><Square fill="currentColor" size={15}/></button>
        <button data-tooltip aria-label="Lặp A–B" aria-pressed={mix.loop} onClick={()=>engine.configure({loop:!mix.loop})}><Repeat2/></button>
      </div>
      <div className="scrubber">
        {barInput===undefined ? <button ref={badge} className="barBadge" data-tooltip aria-label="Đến ô nhịp"
          onClick={()=>editBar('')}>Ô {score.timing.bars[Math.max(0,upper(score.timing.bars,clock.time,b=>b.ms)-1)]?.number}</button> :
          <input className="barInput" autoFocus aria-label="Số ô nhịp" inputMode="numeric" value={barInput}
            onBlur={()=>editBar(undefined)} onChange={e=>editBar(e.target.value)}
            onKeyDown={e=>{
              if(e.key==='Escape') editBar(undefined)
              if(e.key==='Enter') {
                const bar=score.timing.bars.find(b=>b.number===barInput.trim())
                if(bar) {engine.seek(bar.ms);editBar(undefined)}
                else e.currentTarget.select()
              }
            }}/>}
        <output ref={current}>00:00</output>
        <div className="seekTrack">
        {tip.content && <AnimatedPopover className="hint seekHint" role="tooltip"
          style={{left:tip.content.x}} {...tip.props}>{tip.content.text}</AnimatedPopover>}
        <input type="range" aria-label="Tua bản nhạc" min={0} max={Math.ceil(duration)} step={1} defaultValue={0}
          ref={slider} onPointerLeave={()=>preview(undefined)} onPointerMove={e=>{
            const {width,left}=e.currentTarget.getBoundingClientRect()
            const x=e.clientX-left
            const t=duration*clamp((x-7)/Math.max(1,width-14),0,1)
            const bars=score.timing.bars
            const bar=bars[Math.max(0,upper(bars,t,b=>b.ms)-1)]
            preview({x:clamp(x,60-left,innerWidth-left-60),text:'Ô '+bar?.number+' · '+timestamp(t)})
          }} onInput={e=>engine.seek(+e.currentTarget.value)}/>
        </div>
        <span>{timestamp(duration)}</span>
      </div>
      <div className="tools">
        <meter ref={peak} min="0" max="1" data-tooltip aria-label="Mức âm thanh"/>
        <label className="master" data-tooltip="Master Volume"><Volume2/>
          <input type="range" aria-label="Master Volume" min={0} max={400} value={Math.round(mix.volume*100)} data-boost={mix.volume>1}
            style={{'--progress':mix.volume*25+'%'} as React.CSSProperties}
            onChange={e=>engine.configure({volume:+e.target.value/100})}/>
          <output>{Math.round(mix.volume*100)}%</output>
        </label>
        <SpeedPopover speed={mix.speed} disabled={engine.counting} open={panel==='speed'}
          toggle={()=>menu('speed')} change={speed=>engine.configure({speed})}/>
        <button data-tooltip aria-label="Piano Roll" disabled={editing} aria-pressed={roll} onClick={()=>showRoll(!roll)}><Piano/><span>Piano Roll</span></button>
        <button data-tooltip aria-label={score.sync.lyrics.length?'Karaoke':'Bản nhạc không có lời'} aria-pressed={karaoke}
          disabled={editing || !score.sync.lyrics.length} onClick={()=>setKaraoke(!karaoke)}><MicVocal/><span>Karaoke</span></button>
        <button data-tooltip aria-label="Tùy chỉnh" className="tune" aria-expanded={panel==='settings'} onClick={()=>menu('settings')}><SlidersHorizontal/></button>
      </div>
      {settings.content && <Settings motion={settings.props} engine={engine} clock={clock} close={()=>open('')}/>}
    </footer>
  </main>
}
