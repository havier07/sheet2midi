import { timing, rememberSpeed, type TimingSnapshot } from '../utils/jobTiming'
import { Filename } from './Filename'
import { cacheCheck, importPreflight, type ImportConfig, type Preflight } from '../utils/importPreflight'
import { AnimatedModal } from './Motion'
import { apiBase } from '../apiBase.ts'
import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, FileUp, GripVertical, X } from 'lucide-react'
import { JobRequestError, Sheet2MidiClient, type Progress, type JobDiagnostic,
  type ExportFormat, type StageEstimate } from '../sdk/sheet2midiClient'

const steps=['Nhập tệp','Sơ xử lý','Nhận dạng','Ghép lời','Kiểm tra','Biên dịch','Hoàn tất']
const stages=['INGESTION','PREPROCESSING','OMR_RECOGNITION','TEXT_AND_MERGE','SANITIZATION','COMPILATION']

export type ImportState={phase:'running'|'failed'|'done';event?:Progress;estimate?:TimingSnapshot;message?:string}

type Props={
  visible:boolean
  minimize:()=>void
  report:(state:ImportState)=>void
  motion:React.HTMLAttributes<HTMLDialogElement>
  initial:File[]
  apiKey:string
  close:()=>void
  ready:(id:string,name:string,ctx:AudioContext|undefined,key:string,formats?:ExportFormat[])=>void
}

export function duration(seconds:number) {
  if(seconds>0 && seconds<1) return '<1s'
  const s=Math.max(0,Math.ceil(seconds))
  return s<60 ? s+'s' : Math.floor(s/60)+' phút '+String(s%60).padStart(2,'0')+'s'
}

const estimateTime=(s:number)=>'khoảng '+duration(s)

function badge(row:StageEstimate,estimate:TimingSnapshot) {
  const spent=row.elapsed_seconds+(row.status==='running'?estimate.delta:0)
  const budget=row.estimated_seconds*estimate.scaleRatio
  if(row.status==='pending') return estimateTime(budget)
  if(row.status==='running') {
    const overtime=spent-row.estimated_seconds
    const detail=overtime>0?'vượt dự kiến +'+duration(overtime):'Còn '+estimateTime(Math.max(1,budget-spent))
    return 'Đã '+duration(spent)+' · '+detail
  }
  return duration(spent)
}

function Timing({event,estimate}:{event:Progress;estimate:TimingSnapshot}) {
  const list=useRef<HTMLDivElement>(null)
  const running=event.status==='running'
  const rows=event.stage_estimates??[]
  const active=rows.findIndex(r=>r.status==='running')
  useEffect(()=>{
    const box=list.current
    const item=box?.children[active] as HTMLElement|undefined
    if(box && item) box.scrollTop=item.offsetTop-box.clientHeight/2+item.offsetHeight/2
  },[active])
  if(!rows.length) return null
  const {left,elapsed,finishing}=estimate
  return <section className="jobTiming" aria-label="Thời gian xử lý">
    <div className="jobTotals">
      <span>Tổng dự kiến<strong>{estimateTime(elapsed+left)}</strong></span>
      <span>Đã chạy<strong>{duration(elapsed)}</strong></span>
      <span>Còn lại<strong>{!running?'—':finishing?'đang hoàn tất...':left>0?estimateTime(left):'Đang ước tính…'}</strong></span>
    </div>
    <div ref={list} className="jobPhases">{rows.map((row,i)=>
      <div key={i} data-status={row.status}>
        <span>{row.label}</span>
        <span className="timeBadge" data-tooltip aria-label={row.status==='running'?'Dự kiến '+duration(row.estimated_seconds):undefined}>
          {badge(row,estimate)}
        </span>
      </div>)}</div>
  </section>
}

function Diagnostic({detail}:{detail:JobDiagnostic}) {
  const [copy,setCopy]=useState('Copy')
  const data=JSON.stringify(detail,null,2)
  async function copyDetail() {
    try {await navigator.clipboard.writeText(data);setCopy('Đã sao chép')}
    catch {setCopy('Hãy chọn và sao chép văn bản bên dưới')}
  }
  return <div className="diagnostic">
    <div role="alert"><strong>{detail.user_message || detail.message}</strong>
      <div>{detail.user_action}</div></div>
    <details><summary>Chi tiết kỹ thuật</summary>
      <button onClick={copyDetail}>{copy}</button>
      <pre>{data}</pre>
    </details>
  </div>
}

export default function JobProgressPanel({visible,minimize,report,motion,initial,apiKey,close,ready}:Props) {
  const dragDepth=useRef(0)
  const [dragging,setDragging]=useState(false)
  const [estimate,setEstimate]=useState<TimingSnapshot>()
  function resetDrag() {
    dragDepth.current=0
    setDragging(false)
  }
  useEffect(()=>{
    window.addEventListener('blur',resetDrag)
    return ()=>window.removeEventListener('blur',resetDrag)
  },[])
  const [files,setFiles]=useState(initial)
  const [key,setKey]=useState(apiKey)
  const [busy,setBusy]=useState(false)
  const [range,setRange]=useState('')
  const [config,setConfig]=useState<ImportConfig|null>()
  const [probe,setProbe]=useState<{files:File[];range:string;result:Preflight}>()
  const [hit,setHit]=useState(false)
  const result=probe?.files===files && probe.range===range ? probe.result : undefined
  const [advanced,expand]=useState(false)
  const showRange=files.length===1 && (files[0].type==='application/pdf' || /\.pdf$/i.test(files[0].name)
    || (probe?.files===files && probe.result.pdf))
  useEffect(()=>{
    const controller=new AbortController()
    fetch(apiBase+'/api/health',{signal:AbortSignal.any([controller.signal,AbortSignal.timeout(950)])})
      .then(r=>r.json()).then(data=>setConfig(data.limits && data.eta?data:null))
      .catch(()=>{if(!controller.signal.aborted) setConfig(null)})
    return ()=>controller.abort()
  },[])
  useEffect(()=>{
    if(!files.length || config===undefined) return
    const controller=new AbortController()
    const {signal}=controller
    importPreflight(files,config??undefined,range,signal).then(result=>{
      if(!signal.aborted) setProbe({files,range,result})
    }).catch(()=>{if(!signal.aborted) setError('Không đọc được tệp. Hãy chọn lại.')})
    return ()=>controller.abort()
  },[files,config,range])
  useEffect(()=>{
    setHit(false)
    if(!result || result.blockingErrors.length || busy || !config || !crypto.subtle) return
    const controller=new AbortController()
    const timer=setTimeout(()=>{
      cacheCheck(files,result.pdf?range:'',apiBase,key,controller.signal)
        .then(v=>{if(!controller.signal.aborted) setHit(!!v)}).catch(()=>{})
    },60)
    return ()=>{clearTimeout(timer);controller.abort()}
  },[files,key,range,result,busy,config])
  const [job,setJob]=useState('')
  const [log,setLog]=useState<Progress[]>([])
  const [error,setError]=useState('')
  const [diagnostic,setDiagnostic]=useState<JobDiagnostic>()
  const [cache,setCache]=useState(false)
  const input=useRef<HTMLInputElement>(null)
  const history=useRef<HTMLDivElement>(null)
  const cleanup=useRef(()=>{})
  const current=log.at(-1)
  useEffect(()=>{
    if(history.current) history.current.scrollTop=history.current.scrollHeight
  },[log.length,visible])
  const step=current?.status.startsWith('completed')?6:stages.indexOf(
    log.filter(e=>e.status==='running').at(-1)?.stage??'')
  useEffect(()=>()=>cleanup.current(),[])
  function dismiss() {
    if(busy) minimize()
    else close()
  }
  function choose(list:FileList|null,append=false) {
    if(list?.length && !busy) {
      setRange('');setFiles(append?[...files,...Array.from(list)]:Array.from(list));setError('');setDiagnostic(undefined);setLog([]);setCache(false)
    }
  }
  function move(from:number,to:number) {
    if(busy || !files[from] || !files[to]) return
    const next=files.slice()
    next.splice(to,0,...next.splice(from,1))
    setFiles(next)
  }
  async function start() {
    if(!result || result.blockingErrors.length || busy) return
    cleanup.current()
    resetDrag()
    setEstimate(undefined)
    report({phase:'running'})
    setBusy(true);setError('');setDiagnostic(undefined);setLog([]);setCache(false);setJob('')
    const client=new Sheet2MidiClient(apiBase,key)
    const controller=new AbortController()
    let ctx:AudioContext|undefined
    let stop=()=>{}
    let timer:number|undefined
    let ticker:number|undefined
    let ratio:number|undefined
    cleanup.current=()=>{
      if(controller.signal.aborted) return
      controller.abort();stop();clearTimeout(timer);clearInterval(ticker)
      if(ctx && ctx.state!=='closed') void ctx.close()
      ctx=undefined
    }
    function fail(e:Error) {
      if(controller.signal.aborted) return
      cleanup.current();setBusy(false)
      report({phase:'failed',message:e.message})
      if(e instanceof JobRequestError) setDiagnostic(e.detail)
      else setError(e.message)
    }
    try {
      // Unlock audio from the upload click before the network round trip.
      try {
        ctx=new AudioContext({latencyHint:'interactive'})
        void ctx.resume().catch(()=>{})
      } catch { /* Conversion is available even without Web Audio. */ }
      const signal=controller.signal
      const large=files.reduce((size,file)=>size+file.size,0)>=4*1024*1024
      const directUpload=large && !!crypto.subtle &&
        (await (await fetch(apiBase+'/api/health',{signal,cache:'no-store'})).json()).mode==='cloud'
      const info=await client.submitJob(files.length===1?files[0]:files,{signal,directUpload,page_range:result.pdf?range.trim():undefined})
      if(controller.signal.aborted) return
      // Multiple tabs can join a single queued or running job. Keep the
      // countdown visible until the shared result actually exists.
      const complete=info.cache_hit && info.status?.startsWith('completed')
      setJob(complete?'':info.job_id);setCache(!!complete)
      const queue:Progress[]=[]
      function display() {
        const event=queue.shift()
        timer=undefined
        if(!event) return
        clearInterval(ticker)
        let last=0
        const update=()=>{
          const now=Date.now()
          const estimate=timing(event,now,ratio,now-last>=5000)
          if(now-last>=5000) {
            ratio=estimate.scaleRatio
            last=now
          }
          setEstimate(estimate)
          report({phase:'running',event,estimate})
        }
        update()
        if(event.status==='running') ticker=window.setInterval(update,1000)
        setLog(prev=>prev.at(-1)?.message===event.message && prev.at(-1)?.stage===event.stage
          ? [...prev.slice(0,-1),event] : [...prev,event])
        if(event.status==='failed' || event.status==='cancelled') {
          fail(event.error?new JobRequestError(event.error):new Error('Đã hủy tác vụ.'))
        } else if(event.status==='completed' || event.status==='completed_with_warnings') {
          if(!info.cache_hit) rememberSpeed(event,result!.pdf?'pdf':'image')
          setJob('')
          timer=window.setTimeout(()=>{
            const audio=ctx
            ctx=undefined
            ready(info.job_id,files[0].name.normalize('NFC'),audio,key,info.export_formats)
          },450)
        } else timer=window.setTimeout(display,queue.length>7?0:140)
      }
      stop=client.subscribeProgress(info,event=>{
        if(complete && event.status==='running') return
        queue.push(event)
        if(timer===undefined) display()
      },fail)
    } catch(e) {fail(e as Error)}
  }
  // Hiding the dialog must not unmount the subscription, log or audio unlock.
  if(!visible) return null
  return <AnimatedModal {...motion} className="jobPanel" aria-label="Nhập bản nhạc"
    onCancel={e=>{e.preventDefault();dismiss()}}
    onClick={e=>{if(e.target===e.currentTarget) dismiss()}}
    onDragEnter={e=>{
      if(busy || !e.dataTransfer.types.includes('Files')) return
      e.preventDefault()
      if(++dragDepth.current===1) setDragging(true)
    }}
    onDragLeave={()=>{
      if(dragDepth.current && --dragDepth.current===0) setDragging(false)
    }}
    onDragEnd={resetDrag}
    onDragOver={e=>{e.preventDefault();e.stopPropagation()}}
    onDrop={e=>{e.preventDefault();e.stopPropagation();resetDrag();if(e.dataTransfer.types.includes('Files')) choose(e.dataTransfer.files,true)}}>
    <div className="row"><h2>Nhập bản nhạc</h2>
      <button data-tooltip aria-label="Đóng" onClick={dismiss}><X/></button></div>
    <input hidden multiple type="file" ref={input} onChange={e=>{choose(e.target.files);e.target.value=''}}/>
    {!busy && <button className="fileZone" data-ready={dragging} onClick={()=>input.current?.click()}>
      <FileUp/>{dragging?'Thả tệp vào đây để thêm':'Chọn hoặc thả một bản nhạc hay nhiều ảnh'}</button>}
    {!!files.length && <ol>{files.map((file,i)=><li key={i} draggable={!busy}
      onDragStart={e=>e.dataTransfer.setData('text/page',String(i))}
      onDrop={e=>{
        if(e.dataTransfer.types.includes('Files')) return
        const from=e.dataTransfer.getData('text/page')
        if(from!=='') {e.stopPropagation();e.preventDefault();move(+from,i)}
      }}>
      {files.length>1 && <GripVertical/>}{i+1}. <Filename name={file.name}/>
      <small>{file.size<1048576?Math.ceil(file.size/1024)+' KB':(file.size/1048576).toFixed(1)+' MB'}</small>
      {files.length>1 && <>
        <button data-tooltip aria-label="Đưa lên" disabled={busy||!i} onClick={()=>move(i,i-1)}><ArrowUp/></button>
        <button data-tooltip aria-label="Đưa xuống" disabled={busy||i===files.length-1} onClick={()=>move(i,i+1)}><ArrowDown/></button>
      </>}
      {!busy && <button data-tooltip aria-label="Xóa tệp" onClick={()=>{setRange('');setFiles(files.filter((_,j)=>j!==i))}}><X/></button>}
    </li>)}</ol>}
    {!busy && result && <div className="preflight" aria-live="polite">
      {result.selected!=null && <strong>{result.selected} trang · </strong>}
      {hit?'Đã có trong bộ nhớ đệm':result.eta && <>Dự kiến {duration(result.eta[0])} – {duration(result.eta[1])}
        {result.pdf && !result.selected?' / trang':''}</>}
      {result.blockingErrors.map(text=><div role="alert" key={text}>{text}</div>)}
      {result.warnings.map(text=><div className="warning" key={text}>{text}</div>)}
    </div>}
    {!busy && <small>Hỗ trợ MIDI (.mid, .midi), MusicXML, MXL, MEI, ABC, Kern, MuseScore, PDF và ảnh. Kéo ảnh để sắp xếp thứ tự trang.</small>}
    {(busy||log.length>0) && <>
      <div className="row"><strong>{cache?'Đã có trong bộ nhớ đệm':'Tiến trình'}</strong>
        <b className="jobPercent">{current?.progress??0}%</b></div>
      <div className="jobTrack"><div style={{transform:'scaleX('+((current?.progress??0)/100)+')'}}/></div>
      <div className="jobSteps">{steps.map((name,i)=><span key={name} aria-current={i<=step}>{name}</span>)}</div>
      {current && estimate && !cache && <Timing event={current} estimate={estimate}/>}
      {!current && busy && <p>{job?'Đang chờ lượt xử lý…':'Đang tải tệp…'}</p>}
      <div role="log" ref={history}>{log.map((e,i)=><div key={e.seq_id??i}>{e.progress}% · {e.message}</div>)}</div>
    </>}
    {diagnostic && <Diagnostic detail={diagnostic}/>}
    {error && <p role="alert">{error}</p>}
    {!busy && <details className="advanced" open>
      <summary aria-expanded={advanced} onClick={e=>{e.preventDefault();expand(!advanced)}}>Tùy chọn nâng cao</summary>
      <div className="advancedFields" inert={!advanced}><div>
      <input type="password" placeholder="Khóa API (nếu có)" aria-label="Khóa API"
        disabled={busy} value={key} onChange={e=>setKey(e.target.value)}/>
      {showRange && <label>Khoảng trang (VD: 1-5)
        <input aria-label="Khoảng trang PDF" placeholder="1-5" maxLength={1024}
          value={range} onChange={e=>setRange(e.target.value)}/></label>}
      </div></div>
    </details>}
    <div className="row submit">
      {busy?<><button onClick={minimize}>Chạy ngầm</button>
        <button disabled={!job} onClick={()=>void new Sheet2MidiClient(apiBase,key).cancelJob(job)
        .catch(e=>setError(e.message))}>Hủy</button></>:
        <button className="convert" disabled={!files.length || !result || !!result.blockingErrors.length} onClick={start}>Chuyển đổi</button>}
    </div>
  </AnimatedModal>
}
