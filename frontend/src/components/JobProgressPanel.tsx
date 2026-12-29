import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, FileUp, GripVertical, X } from 'lucide-react'
import { Sheet2MidiClient, type Progress } from '../sdk/sheet2midiClient'

const steps=['Nhập tệp','Sơ xử lý','Nhận dạng','Ghép lời','Kiểm tra','Biên dịch','Hoàn tất']
const stages=['INGESTION','PREPROCESSING','OMR_RECOGNITION','TEXT_AND_MERGE','SANITIZATION','COMPILATION']

type Props={
  initial:File[]
  apiKey:string
  close:()=>void
  ready:(id:string,name:string,ctx:AudioContext|undefined,key:string)=>void
}

export default function JobProgressPanel({initial,apiKey,close,ready}:Props) {
  const [files,setFiles]=useState(initial)
  const [key,setKey]=useState(apiKey)
  const [busy,setBusy]=useState(false)
  const [job,setJob]=useState('')
  const [log,setLog]=useState<Progress[]>([])
  const [error,setError]=useState('')
  const [cache,setCache]=useState(false)
  const input=useRef<HTMLInputElement>(null)
  const dialog=useRef<HTMLDialogElement>(null)
  const cleanup=useRef(()=>{})
  const current=log.at(-1)
  const step=current?.status.startsWith('completed')?6:stages.indexOf(
    log.filter(e=>e.status==='running').at(-1)?.stage??'')
  useEffect(()=>{
    const modal=dialog.current!
    modal.showModal()
    return ()=>{cleanup.current();modal.close()}
  },[])
  function choose(list:FileList|null) {
    if(list?.length && !busy) {
      setFiles(Array.from(list));setError('');setLog([]);setCache(false)
    }
  }
  function move(from:number,to:number) {
    if(busy || !files[from] || !files[to]) return
    const next=files.slice()
    next.splice(to,0,...next.splice(from,1))
    setFiles(next)
  }
  async function start() {
    cleanup.current()
    setBusy(true);setError('');setLog([]);setCache(false);setJob('')
    const client=new Sheet2MidiClient('',key)
    const controller=new AbortController()
    let ctx:AudioContext|undefined
    let stop=()=>{}
    let timer:number|undefined
    cleanup.current=()=>{
      controller.abort();stop();clearTimeout(timer)
      void ctx?.close()
    }
    function fail(e:Error) {
      if(controller.signal.aborted) return
      cleanup.current();setBusy(false);setError(e.message)
    }
    try {
      // Unlock audio from the upload click before the network round trip.
      try {
        ctx=new AudioContext({latencyHint:'interactive'})
        void ctx.resume().catch(()=>{})
      } catch { /* Conversion is available even without Web Audio. */ }
      const info=await client.submitJob(files.length===1?files[0]:files,{signal:controller.signal})
      if(controller.signal.aborted) return
      setJob(info.job_id);setCache(info.cache_hit)
      const queue:Progress[]=[]
      function display() {
        const event=queue.shift()
        timer=undefined
        if(!event) return
        setLog(prev=>[...prev,event])
        if(event.status==='failed' || event.status==='cancelled') {
          fail(new Error(event.error?event.error.code+' · '+event.error.message:'Đã hủy tác vụ.'))
        } else if(event.status==='completed' || event.status==='completed_with_warnings') {
          setJob('')
          timer=window.setTimeout(()=>{
            const audio=ctx
            ctx=undefined
            ready(info.job_id,files[0].name.normalize('NFC'),audio,key)
          },450)
        } else timer=window.setTimeout(display,140)
      }
      stop=client.subscribeProgress(info,event=>{
        queue.push(event)
        if(timer===undefined) display()
      },fail)
    } catch(e) {fail(e as Error)}
  }
  return <dialog ref={dialog} className="jobPanel" aria-label="Nhập bản nhạc"
    onCancel={e=>{e.preventDefault();if(!busy) close()}}
    onDragOver={e=>{e.preventDefault();e.stopPropagation()}}
    onDrop={e=>{e.preventDefault();e.stopPropagation();choose(e.dataTransfer.files)}}>
    <div className="row"><h2>Nhập bản nhạc</h2>
      <button disabled={busy} title="Đóng" onClick={close}><X/></button></div>
    <input hidden multiple type="file" ref={input} onChange={e=>{choose(e.target.files);e.target.value=''}}/>
    {!busy && <button className="fileZone" onClick={()=>input.current?.click()}>
      <FileUp/>Chọn hoặc thả một bản nhạc hay nhiều ảnh</button>}
    {!!files.length && <ol>{files.map((file,i)=><li key={i} draggable={!busy}
      onDragStart={e=>e.dataTransfer.setData('text/page',String(i))}
      onDrop={e=>{
        const from=e.dataTransfer.getData('text/page')
        if(from!=='') {e.stopPropagation();e.preventDefault();move(+from,i)}
      }}>
      {files.length>1 && <GripVertical/>}{i+1}. <span>{file.name}</span>
      {files.length>1 && <>
        <button title="Đưa lên" disabled={busy||!i} onClick={()=>move(i,i-1)}><ArrowUp/></button>
        <button title="Đưa xuống" disabled={busy||i===files.length-1} onClick={()=>move(i,i+1)}><ArrowDown/></button>
      </>}
    </li>)}</ol>}
    {!busy && <small>MusicXML, MXL, MEI, ABC, Kern, MuseScore. PDF và ảnh có thể sắp trang, nhận dạng từ S4.</small>}
    {(busy||log.length>0) && <>
      <div className="row"><strong>{cache?'Đã có trong bộ nhớ đệm':'Tiến trình'}</strong>
        <b>{current?.progress??0}%</b></div>
      <div className="jobTrack"><div style={{width:(current?.progress??0)+'%'}}/></div>
      <div className="jobSteps">{steps.map((name,i)=><span key={name} aria-current={i<=step}>{name}</span>)}</div>
      <div role="log">{log.map(e=><div key={e.stage}>{e.progress}% · {e.message}</div>)}</div>
    </>}
    {error && <p role="alert">{error}</p>}
    <div className="row">
      <input type="password" placeholder="Khóa API (nếu có)" aria-label="Khóa API"
        disabled={busy} value={key} onChange={e=>setKey(e.target.value)}/>
      {busy?<button disabled={!job} onClick={()=>void new Sheet2MidiClient('',key).cancelJob(job)
        .catch(e=>setError(e.message))}>Hủy</button>:
        <button className="convert" disabled={!files.length} onClick={start}>Chuyển đổi</button>}
    </div>
  </dialog>
}
