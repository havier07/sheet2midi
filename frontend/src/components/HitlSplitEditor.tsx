import { SelectDropdown } from './SelectDropdown'
import { apiBase } from '../apiBase.ts'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Trash2, Undo2, Redo2, Volume2, X, TriangleAlert } from 'lucide-react'
import { JobRequestError, Sheet2MidiClient, type ScoreEdit } from '../sdk/sheet2midiClient'
import { clamp, loadScore, prepareScore, type Score } from '../player/score'
import './hitl.css'

import { AnimatedPopover } from './Motion'
import { usePresence } from './usePresence'
import { Preview, Splitter } from './SourcePane'
import { adjacentAnchor, bindSteps, durations, historyEntry, type HistoryEntry } from './editHistory'

const labels=['Tròn','Trắng','Đen','Đơn','Kép','Tam','Tứ']
const names=['Đô','Đô♯','Rê','Rê♯','Mi','Fa','Fa♯','Sol','Sol♯','La','La♯','Si']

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

function DurationIcon({index}:{index:number}) {
  return <svg viewBox="0 0 24 32" width="22" height="29" aria-hidden>
    <ellipse cx={index?8:12} cy={index?26:18} rx={index?5:7} ry={index?3.5:4.5}
      transform={index?'rotate(-24 8 26)':''} fill={index<2?'none':'currentColor'}
      stroke="currentColor" strokeWidth={index<2?2.2:1}/>
    {index>0 && <path d="M12.6 25V2" stroke="currentColor" strokeWidth="1.7"/>}
    {Array.from({length:Math.max(0,index-2)},(_,i)=><path key={i} transform={'translate(0 '+i*4.6+')'}
      d={i===index-3?'M12 2 Q14 5 18 7 Q23 10 19 16 Q20 11 16 9 L12 6Z':
        'M12 2 Q14 5 18 7 Q21 9 20 11 Q18 9 16 8 L12 6Z'} fill="currentColor"/>)}
  </svg>
}

type Props={
  score:Score
  apiKey:string
  saving:(busy:boolean)=>void
  replace:(score:Score)=>Promise<void>
  listen:(value:number|{ms:number;endMs:number})=>void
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
  const [hint,setHint]=useState('')
  const [conflict,setConflict]=useState(false)
  const [ratio,resizePanes]=useState(45)
  const [lyricsOpen,openLyrics]=useState(false)
  const lyricMenu=usePresence(lyricsOpen)
  const undo=useRef<HistoryEntry[]>([])
  const redo=useRef<HistoryEntry[]>([])
  const latest=useRef(selected)
  latest.current=selected
  const lyricBox=useRef<HTMLDivElement>(null)
  const warnings=useMemo(()=>{
    const bars=new Map<string,number>()
    items.forEach((e,i)=>{
      if(!bars.has(e.measure_id) && (e.rhythm_warning || e.lyrics.some(l=>l.text_warning))) bars.set(e.measure_id,i)
    })
    return [...bars.values()]
  },[items])
  const chords=useMemo(()=>{
    const doc=new DOMParser().parseFromString(score.mei,'application/xml')
    const ids=new Map(items.map((item,i)=>[item.mei_xml_id,i]))
    const ends=new Map<number,number>()
    for(const chord of doc.querySelectorAll('chord')) {
      const indices=Array.from(chord.querySelectorAll('note'),n=>ids.get(n.getAttribute('xml:id')!))
        .filter((i):i is number=>i!==undefined)
      for(const i of indices) ends.set(i,Math.max(...indices))
    }
    return ends
  },[score.mei,items])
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
  async function patch(base:Score,changes:ScoreEdit[]) {
    const data=await new Sheet2MidiClient(apiBase,apiKey).patchScore(base.id,base.sync.score_version,changes)
    return prepareScore(base.id,base.base,data.sync,data.timeline,data.mei,
      Uint8Array.from(atob(data.midi),c=>c.charCodeAt(0)).buffer)
  }
  async function save(changes:ScoreEdit[],direction?:'undo'|'redo') {
    setBusy(true)
    saving(true)
    setError('')
    const from=direction==='undo'?undo.current:redo.current
    const to=direction==='undo'?redo.current:undo.current
    const entry=direction && from.at(-1)
    try {
      let next=await patch(score,changes)
      const last=changes.at(-1)!
      const inserted=last.op==='INSERT_NOTE' || last.op==='INSERT_REST'
      const position=entry ? (direction==='undo'?entry.before:entry.after)
        : inserted ? (chords.get(index)??index)+1
        : last.op==='DELETE_EVENT' && item.rest ? Math.max(0,index-1) : latest.current
      if(entry) {
        from.pop()
        to.push(entry)
        // INSERT_NOTE receives its note ID only in the response.
        if(direction==='undo' && entry.lyrics?.length) {
          const note_id=next.meta.editor![position].note_id
          try {
            next=await patch(next,entry.lyrics.map(({verse,text})=>({op:'UPDATE_LYRIC',note_id,verse,text})))
          } catch(e) {
            undo.current=[]
            redo.current=[]
            failure(e)
          }
        }
      } else {
        const record=historyEntry(items,changes,index,position)
        redo.current=[]
        if(record) {
          undo.current.push(record)
          if(undo.current.length>100) undo.current.shift()
        } else undo.current=[]
      }
      select(clamp(position,0,(next.meta.editor?.length??1)-1))
      await replace(next)
    } catch(e) {failure(e)}
    finally {setPending([]);setBusy(false);saving(false)}
  }
  function travel(direction:'undo'|'redo') {
    if(busy || conflict) return
    if(pending.length) {
      if(direction==='undo') {
        clearTimeout(timer.current)
        setPending([])
        saving(false)
        const op=pending.at(-1)!.op
        const after=op==='INSERT_NOTE' || op==='INSERT_REST' ? (chords.get(index)??index)+1 : index
        const entry=historyEntry(items,pending,index,after)
        redo.current=entry?[entry]:[]
      }
      return
    }
    const entry=(direction==='undo'?undo:redo).current.at(-1)
    if(entry) void save(bindSteps(direction==='undo'?entry.backward:entry.forward,items),direction)
  }
  function queue(change:ScoreEdit,extra?:ScoreEdit) {
    if(locked) return
    setError('')
    setHint('')
    const batch=pending.filter(c=>c.note_id!==change.note_id || c.op!==change.op ||
      (c.op==='UPDATE_LYRIC' && change.op==='UPDATE_LYRIC' && c.verse!==change.verse))
    if(change.op!=='TOGGLE_TIE' || batch.length===pending.length) batch.push(change)
    if(extra) batch.push(extra)
    setPending(batch)
    saving(!!batch.length)
    clearTimeout(timer.current)
    if(batch.length) timer.current=window.setTimeout(()=>void save(batch),200)
  }
  function focus(i:number,verseId?:string) {
    if(locked || !items[i]) return
    select(i)
    setVerse(verseId??items[i].lyrics[0]?.verse??'1')
    openLyrics(!!verseId)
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
      undo.current=[];redo.current=[]
      setConflict(false);setError('');select(0)
    } catch(e) {failure(e)}
    finally {setBusy(false)}
  }
  const note_id=item?.note_id
  const insertLength=durations.includes(duration)?duration:'1'
  const canDelete=item && !item.grace && (item.rest?adjacentAnchor(items,index)!==undefined:item.pitch!=null) &&
    durations.includes(duration) && !chords.has(index)
  const bar=score.timing.bars.find(b=>b.number===item?.measure)
  const dotHint='API chỉ nhận 7 trường độ cơ bản, chưa hỗ trợ chấm dôi.'
  function shift(delta:number) {
    if(locked || pitch==null) return
    const value=clamp(pitch+delta,0,127)
    if(value===pitch) return
    listen(value)
    queue({op:'UPDATE_PITCH',note_id,pitch:value})
  }
  function resize(i:number) {
    if(!locked && !item.grace && durations[i]!==duration)
      queue({op:'UPDATE_DURATION',note_id,duration_q:durations[i]})
  }
  function tie() {
    if(!locked && pitch!=null && !item.grace) queue({op:'TOGGLE_TIE',note_id})
  }
  function remove() {
    if(!locked && canDelete && !pending.length) {
      openLyrics(false)
      if(item.rest) queue({op:'DELETE_EVENT',note_id})
      else queue({op:'INSERT_REST',note_id,duration_q:duration},{op:'DELETE_EVENT',note_id})
    }
  }
  function jump(step:number) {
    const here=warnings.findIndex(i=>items[i].measure_id===item.measure_id)
    const next=here>=0 ? warnings[(here+step+warnings.length)%warnings.length]
      :step>0 ? warnings.find(i=>i>index)??warnings[0] : [...warnings].reverse().find(i=>i<index)??warnings.at(-1)
    if(next!==undefined) focus(next)
  }
  useEffect(()=>{
    function outside(e:PointerEvent) {
      if(!(e.target as Element).closest('.choices') && !lyricBox.current?.contains(e.target as Node)) openLyrics(false)
    }
    if(lyricsOpen) document.addEventListener('pointerdown',outside)
    return ()=>document.removeEventListener('pointerdown',outside)
  },[lyricsOpen])
  useEffect(()=>{
    function shortcut(e:KeyboardEvent) {
      if(!item || e.defaultPrevented || e.isComposing || e.altKey || document.querySelector('dialog[open]')) return
      const target=e.target as Element
      if(e.key==='Escape' && lyricsOpen) {openLyrics(false);root.current?.focus();return}
      if(target.closest('input,select,textarea,[contenteditable],.popup,.splitter') ||
        document.querySelector('.popup[data-exit=false]:not(.lyricMenu)')) return
      const key=e.key.toLowerCase()
      if(e.ctrlKey || e.metaKey) {
        if(key!=='z') return
        travel(e.shiftKey?'redo':'undo')
      } else if(key==='arrowup' || key==='arrowdown') shift((key==='arrowup'?1:-1)*(e.shiftKey?12:1))
      else if(key==='arrowleft' || key==='arrowright') focus(index+(key==='arrowleft'?-1:1))
      else if(/^[1-7]$/.test(key)) resize(+key-1)
      else if(key==='t') tie()
      else if(key==='delete' || key==='backspace') remove()
      else if(key==='.') setHint(dotHint)
      else if(key===' ') {if(!e.repeat && bar) listen(bar)}
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown',shortcut)
    return ()=>window.removeEventListener('keydown',shortcut)
  })
  if(!item) return <p>Không còn nốt để sửa.</p>
  const source=(lyricsOpen && line?.source) || item.source || line?.source
  const status=busy || pending.length?'Đang lưu…':error?'Chưa lưu':'Đã lưu · v'+version
  return <section className="hitl" ref={root} tabIndex={-1} data-version={version}>
    <div className="editBar" role="toolbar" aria-label="Sửa bản nhạc">
      <div className="editGroup">
        <button disabled={locked || !index} title="Nốt trước" onClick={()=>focus(index-1)}><ChevronLeft/></button>
        <strong>Ô {item.measure} · Bè {item.voice}</strong>
        <button disabled={locked || index===items.length-1} title="Nốt sau" onClick={()=>focus(index+1)}><ChevronRight/></button>
        {!!warnings.length && <div className="issues">
          <TriangleAlert size={14}/>{warnings.length} cảnh báo
          <button title="Cảnh báo trước" disabled={locked} onClick={()=>jump(-1)}>Trước</button>
          <button title="Cảnh báo sau" disabled={locked} onClick={()=>jump(1)}>Sau</button>
        </div>}
      </div>
      <div className="editGroup">
        <button title="Giảm nửa cung" disabled={locked || !pitch} onClick={()=>shift(-1)}><ArrowDown/></button>
        <b>{pitch==null?item.rest?'Lặng':'Gõ':names[pitch%12]+(Math.floor(pitch/12)-1)}</b>
        <button title="Tăng nửa cung" disabled={locked || pitch==null || pitch===127} onClick={()=>shift(1)}><ArrowUp/></button>
        <div className="accidentals" title="API chỉ nhận cao độ MIDI. Dùng ↑ hoặc ↓ để đổi nửa cung.">
          {['♯','♭','♮'].map(symbol=><button disabled key={symbol}>{symbol}</button>)}
        </div>
      </div>
      <div className="editGroup">
        <div className="durations">{durations.map((q,i)=><button key={q} disabled={locked || item.grace}
          title={labels[i]} aria-label={labels[i]} aria-pressed={duration===q} onClick={()=>resize(i)}>
          <DurationIcon index={i}/><small>{i+1}</small></button>)}</div>
        <span title={dotHint}><button className="dot" disabled aria-label="Chấm dôi">.</button></span>
      </div>
      <div className="editGroup">
        <button disabled={locked} onClick={()=>{
          listen(pitch??60)
          queue({op:'INSERT_NOTE',note_id,pitch:pitch??60,duration_q:insertLength})
        }}>+ Nốt</button>
        <button disabled={locked} onClick={()=>queue({op:'INSERT_REST',note_id,duration_q:insertLength})}>+ Lặng</button>
        <button disabled={locked || pitch==null || item.grace} onClick={tie}>Nối nốt</button>
        <button title="Xóa sự kiện" aria-label={item.rest?"Xóa lặng":"Xóa thành lặng"} disabled={locked || !canDelete || !!pending.length}
          onClick={remove}><Trash2/></button>
        <div ref={lyricBox}>
          <button aria-expanded={lyricsOpen} disabled={item.rest || locked} onClick={()=>{
            openLyrics(!lyricsOpen)
            if(!lyricsOpen) requestAnimationFrame(()=>input.current?.focus())
          }}>Sửa lời</button>
          {lyricMenu.content && <AnimatedPopover className="popup lyricMenu" {...lyricMenu.props}>
            {!!item.lyrics.length && <SelectDropdown aria-label="Lời" value={verse} onChange={e=>setVerse(e.target.value)}>
              {item.lyrics.map(l=><option key={l.verse} value={l.verse}>Lời {l.verse}</option>)}
            </SelectDropdown>}
            <input aria-label="Sửa lời" placeholder="Sửa lời…" ref={input} value={text} readOnly={locked}
              maxLength={1024} onChange={e=>queue({op:'UPDATE_LYRIC',note_id,text:e.target.value,verse})}/>
            <button title="Đóng lời" onClick={()=>openLyrics(false)}><X/></button>
          </AnimatedPopover>}
        </div>
      </div>
      <div className="editGroup history">
        <button title="Undo (Ctrl+Z)" disabled={busy || conflict || (!undo.current.length && !pending.length)}
          onClick={()=>travel('undo')}><Undo2/></button>
        <button title="Redo (Ctrl+Shift+Z)" disabled={busy || conflict || !!pending.length || !redo.current.length}
          onClick={()=>travel('redo')}><Redo2/></button>
        <button title="Nghe thử ô hiện tại" disabled={!bar} onClick={()=>bar && listen(bar)}><Volume2/>Nghe ô</button>
        <small role="status" data-saving={busy || !!pending.length}>{status}</small>
      </div>
    </div>
    {hint && <div role="alert">{hint}<button aria-label="Đóng gợi ý" onClick={()=>setHint('')}><X/></button></div>}
    {error && <div role="alert">{error} {conflict && <button onClick={reload}>Tải bản mới</button>}
      <button aria-label="Đóng thông báo" onClick={()=>setError('')} disabled={conflict}><X/></button></div>}
    <div className="editPanes" style={{'--split':ratio+'%'} as React.CSSProperties}>
      {source && <><Preview base={score.base} apiKey={apiKey} region={source}/>
        <Splitter ratio={ratio} resize={resizePanes}/></>}
      {children(preview,item.mei_xml_id,edit)}
    </div>
  </section>
}
