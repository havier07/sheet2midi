import { SelectDropdown } from './SelectDropdown'
import { apiBase } from '../apiBase.ts'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Trash2 } from 'lucide-react'
import { JobRequestError, Sheet2MidiClient, type ScoreEdit } from '../sdk/sheet2midiClient'
import { clamp, loadScore, prepareScore, type Score, type SourceRegion } from '../player/score'
import './hitl.css'

const durations=['4','2','1','1/2','1/4','1/8','1/16']
const labels=['Tròn','Trắng','Đen','Đơn','Kép','Ba','Bốn']
const names=['Đô','Đô♯','Rê','Rê♯','Mi','Fa','Fa♯','Sol','Sol♯','La','La♯','Si']

function Preview({base,apiKey,region}:{base:string;apiKey:string;region?:SourceRegion}) {
  const view=useRef<HTMLDivElement>(null)
  const [url,setUrl]=useState('')
  const [error,setError]=useState(false)
  const file=region?.preview
  useEffect(()=>{
    setUrl('')
    setError(false)
    if(!file) return
    const controller=new AbortController()
    let src=''
    fetch(base+encodeURIComponent(file),{signal:controller.signal,headers:apiKey?{'X-API-Key':apiKey}:{}})
      .then(r=>{if(!r.ok) throw Error(); return r.blob()})
      .then(blob=>{if(!controller.signal.aborted) setUrl(src=URL.createObjectURL(blob))})
      .catch(()=>{if(!controller.signal.aborted) setError(true)})
    return ()=>{controller.abort();if(src) URL.revokeObjectURL(src)}
  },[base,file,apiKey])
  const [x,y,right,bottom]=region?.source_bbox??[0,0,1,1]
  const scale=clamp(.85/(right-x),1.15,5)
  useLayoutEffect(()=>{
    const el=view.current
    const image=el?.querySelector('img')
    if(!el || !image) return
    const center=()=>{
      el.scrollLeft=(x+right)/2*image.clientWidth-el.clientWidth/2
      el.scrollTop=(y+bottom)/2*image.clientHeight-el.clientHeight/2
    }
    const observer=new ResizeObserver(center)
    observer.observe(image)
    center()
    return ()=>observer.disconnect()
  },[url,x,y,right,bottom,region])
  if(!region) return null
  return <section className="sourcePane">
    <div>Ảnh nguồn {region.approximate && '· vị trí ước tính'}</div>
    <div className="sourceScroll" ref={view}>
      {error?'Không mở được ảnh nguồn.':!url?'Đang tải ảnh…':
        <div style={{position:'relative',width:scale*100+'%'}}>
          <img alt="Ảnh bản nhạc gốc" src={url}/>
          <div className="sourceBox" style={{left:100*x+'%',top:100*y+'%',
            width:100*(right-x)+'%',height:100*(bottom-y)+'%'}}/>
        </div>}
    </div>
  </section>
}

// A disposable rendering copy for the debounce interval. The server owns the
// MusicXML tree, IDs, accidentals across the bar, timing and committed audio.
function previewScore(score:Score,changes:ScoreEdit[]) {
  if(!changes.some(c=>c.op==='UPDATE_PITCH' || c.op==='UPDATE_DURATION' || c.op==='UPDATE_LYRIC')) return score
  const doc=new DOMParser().parseFromString(score.mei,'application/xml')
  const nodes=new Map(Array.from(doc.querySelectorAll('note,rest,syl'),n=>[n.getAttribute('xml:id'),n]))
  for(const change of changes) {
    const item=score.meta.editor?.find(e=>e.note_id===change.note_id)
    if(!item) continue
    const note=nodes.get(item.mei_xml_id)
    if(!note) continue
    if(change.op==='UPDATE_PITCH') {
      const pitch=change.pitch
      note.setAttribute('pname','ccddeffggaab'[pitch%12])
      note.setAttribute('oct',String(Math.floor(pitch/12)-1))
      note.removeAttribute('accid.ges')
      note.removeAttribute('accid')
      note.querySelector('accid')?.remove()
      const mark=doc.createElementNS(note.namespaceURI,'accid')
      mark.setAttribute('accid',[1,3,6,8,10].includes(pitch%12)?'s':'n')
      note.prepend(mark)
    } else if(change.op==='UPDATE_DURATION') {
      const node=note.closest('chord')??note
      node.removeAttribute('dots')
      node.removeAttribute('dur.ppq')
      node.setAttribute('dur',String(2**durations.indexOf(change.duration_q)))
    } else if(change.op==='UPDATE_LYRIC') {
      const id=item.lyrics.find(line=>line.verse===change.verse)?.mei_syl_id
      const syl=id && nodes.get(id)
      if(syl) syl.textContent=change.text.normalize('NFC')
    }
  }
  return {...score,mei:new XMLSerializer().serializeToString(doc)}
}

type Props={
  score:Score
  apiKey:string
  saving:(busy:boolean)=>void
  replace:(score:Score,noteId?:string)=>Promise<void>
  listen:(id:string,delta:number)=>void
  children:(view:Score,selection:string,edit:(id:string)=>void)=>ReactNode
}

export default function HitlSplitEditor({score,apiKey,saving,replace,listen,children}:Props) {
  const items=score.meta.editor!
  const [selected,select]=useState(0)
  const [verse,setVerse]=useState(items[0]?.lyrics[0]?.verse??'1')
  const [pending,setPending]=useState<ScoreEdit[]>([])
  const preview=useMemo(()=>previewScore(score,pending),[score,pending])
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [conflict,setConflict]=useState(false)
  const [insertLength,setLength]=useState('1')
  const root=useRef<HTMLElement>(null)
  const input=useRef<HTMLInputElement>(null)
  const index=Math.min(selected,items.length-1)
  const item=items[index]
  const line=item?.lyrics.find(l=>l.verse===verse)
  const current=pending.filter(c=>c.note_id===item?.note_id)
  const pitch=current.find(c=>c.op==='UPDATE_PITCH')?.pitch??item?.pitch
  const changedDuration=current.find(c=>c.op==='UPDATE_DURATION')
  const duration=changedDuration?.op==='UPDATE_DURATION'?changedDuration.duration_q:item?.duration_q
  const lyric=current.find(c=>c.op==='UPDATE_LYRIC' && c.verse===verse)
  const text=lyric?.op==='UPDATE_LYRIC' && lyric.verse===verse?lyric.text:line?.text??''
  const version=score.sync.score_version
  const structural=pending.some(c=>['DELETE_EVENT','INSERT_REST','INSERT_NOTE'].includes(c.op))
  const locked=busy || conflict || structural
  const timer=useRef<number>(undefined)
  useEffect(()=>()=>clearTimeout(timer.current),[])

  function failure(e:unknown) {
    const detail=e instanceof JobRequestError?e.detail:null
    setConflict(detail?.code==='E404')
    setError(detail?.code==='E404'?'Bản nhạc đã được sửa ở cửa sổ khác.':
      detail?.technical_detail || (e instanceof Error ? e.message : 'Không lưu được thay đổi.'))
  }
  async function save(changes:ScoreEdit[]) {
    setBusy(true)
    try {
      const data=await new Sheet2MidiClient(apiBase,apiKey).patchScore(score.id,version,changes)
      const next=prepareScore(score.id,score.base,data.sync,data.timeline,data.mei,
        Uint8Array.from(atob(data.midi),c=>c.charCodeAt(0)).buffer)
      const last=changes.at(-1)!
      const inserted=last.op==='INSERT_NOTE' || last.op==='INSERT_REST'
      const updated=next.meta.editor??[]
      const target=updated.findIndex(e=>e.note_id===last.note_id)
      const position=clamp((target<0?index:target)+Number(inserted),0,updated.length-1)
      select(position)
      const audition=last.op==='INSERT_NOTE'
      await replace(next,audition?next.meta.editor?.[position]?.note_id:undefined)
    } catch(e) {failure(e)}
    finally {setPending([]);setBusy(false);saving(false)}
  }
  function queue(change:ScoreEdit) {
    if(locked) return
    setError('')
    const batch=pending.filter(c=>c.note_id!==change.note_id || c.op!==change.op ||
      (c.op==='UPDATE_LYRIC' && change.op==='UPDATE_LYRIC' && c.verse!==change.verse))
    batch.push(change)
    setPending(batch)
    saving(true)
    clearTimeout(timer.current)
    timer.current=window.setTimeout(()=>void save(batch),200)
  }
  function focus(i:number,verseId?:string) {
    if(locked || !items[i]) return
    select(i)
    setVerse(verseId??items[i].lyrics[0]?.verse??'1')
    if(verseId) requestAnimationFrame(()=>input.current?.focus())
    else root.current?.focus({preventScroll:true})
  }
  function edit(id:string) {
    const exact=items.findIndex(e=>e.mei_xml_id===id || e.lyrics.some(l=>l.mei_syl_id===id))
    if(exact>=0) return focus(exact,items[exact].lyrics.find(l=>l.mei_syl_id===id)?.verse)
    const measure=items.findIndex(e=>e.measure_id===id && e.rhythm_warning)
    focus(measure>=0?measure:items.findIndex(e=>e.measure_id===id))
  }
  async function reload() {
    setBusy(true)
    try {
      await replace(await loadScore(score.id,new AbortController().signal,apiKey))
      setConflict(false);setError('');select(0)
    } catch(e) {failure(e)}
    finally {setBusy(false)}
  }
  if(!item) return <p>Không còn nốt để sửa.</p>
  const note_id=item.note_id
  function shift(delta:number) {
    if(!locked && pitch!=null && item.pitch!=null) {
      const value=clamp(pitch+delta,0,127)
      listen(note_id,value-item.pitch)
      queue({op:'UPDATE_PITCH',note_id,pitch:value})
    }
  }
  function resize(i:number) {
    if(!locked && !item.grace) {
      if(pitch!=null && item.pitch!=null) listen(note_id,pitch-item.pitch)
      queue({op:'UPDATE_DURATION',note_id,duration_q:durations[i]})
    }
  }
  return <section className="hitl" ref={root} tabIndex={-1} data-version={version}
    onKeyDown={e=>{
      if(e.altKey || e.ctrlKey || e.metaKey || (e.target as Element).closest('input,select')) return
      if(e.key==='ArrowUp' || e.key==='ArrowDown') shift(e.key==='ArrowUp'?1:-1)
      else if(e.key==='ArrowLeft' || e.key==='ArrowRight') focus(index+(e.key==='ArrowLeft'?-1:1))
      else if(/^[1-7]$/.test(e.key)) resize(+e.key-1)
      else return
      e.preventDefault()
    }}>
    <div className="editBar">
      <button disabled={locked || !index} title="Nốt trước" onClick={()=>focus(index-1)}><ChevronLeft/></button>
      <strong>Ô {item.measure} · Bè {item.voice}</strong>
      <button disabled={locked || index===items.length-1} title="Nốt sau" onClick={()=>focus(index+1)}><ChevronRight/></button>
      <button title="Giảm nửa cung" disabled={locked || pitch==null || !pitch} onClick={()=>shift(-1)}><ArrowDown/></button>
      <b>{pitch==null?item.rest?'Lặng':'Gõ':names[pitch%12]+(Math.floor(pitch/12)-1)}</b>
      <button title="Tăng nửa cung" disabled={locked || pitch==null || pitch===127} onClick={()=>shift(1)}><ArrowUp/></button>
      <span>Trường độ</span>
      <div className="durations">{durations.map((q,i)=><button key={q} disabled={locked || item.grace}
        title={labels[i]} aria-pressed={duration===q} onClick={()=>resize(i)}>{i+1}</button>)}</div>
      <small role="status">{busy || pending.length?'Đang lưu…':error?'Chưa lưu':'Đã lưu · v'+version}</small>
    </div>
    <div className="editBar">
      <SelectDropdown aria-label="Trường độ chèn" disabled={locked} value={insertLength} onChange={e=>setLength(e.target.value)}>
        {durations.map((q,i)=><option value={q} key={q}>{labels[i]}</option>)}
      </SelectDropdown>
      <button disabled={locked} onClick={()=>queue({op:'INSERT_NOTE',note_id,pitch:pitch??60,duration_q:insertLength})}>+ Nốt</button>
      <button disabled={locked} onClick={()=>queue({op:'INSERT_REST',note_id,duration_q:insertLength})}>+ Lặng</button>
      <button disabled={locked || pitch==null || item.grace} onClick={()=>queue({op:'TOGGLE_TIE',note_id})}>Nối nốt</button>
      <button title="Xóa sự kiện" disabled={locked} onClick={()=>queue({op:'DELETE_EVENT',note_id})}><Trash2/></button>
      {!!item.lyrics.length && <SelectDropdown aria-label="Lời" value={verse} onChange={e=>setVerse(e.target.value)}>
        {item.lyrics.map(l=><option key={l.verse} value={l.verse}>Lời {l.verse}</option>)}
      </SelectDropdown>}
      <input aria-label="Sửa lời" placeholder="Sửa lời…" ref={input} value={text} readOnly={locked}
        disabled={item.rest} onChange={e=>queue({op:'UPDATE_LYRIC',note_id,text:e.target.value,verse})}/>
      {item.rhythm_warning && <span className="issue">Kiểm tra nhịp</span>}
      {line?.text_warning && <span className="issue">Kiểm tra lời</span>}
    </div>
    {error && <div role="alert">{error} {conflict && <button onClick={reload}>Tải bản mới</button>}</div>}
    <div className="editPanes">
      <Preview base={score.base} apiKey={apiKey} region={line?.source??item.source}/>
      {children(preview,item.mei_xml_id,edit)}
    </div>
  </section>
}
