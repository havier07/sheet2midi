import {useDimension} from '../preferences'
import { SelectDropdown } from './SelectDropdown'
import { apiBase } from '../apiBase.ts'
import { createContext, useContext, useLayoutEffect, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Save, History, ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Trash2, Undo2, Redo2, Volume2, X, TriangleAlert } from 'lucide-react'
import { JobRequestError, Sheet2MidiClient, type ScoreEdit } from '../sdk/sheet2midiClient'
import { clamp, loadScore, prepareScore, type Score } from '../player/score'
import './hitl.css'

import { AnimatedModal, AnimatedPopover } from './Motion'
import { usePresence } from './usePresence'
import { Preview, Splitter } from './SourcePane'
import {durations} from './editHistory'
import {accidentalPitch, audition, dotted, draftView, enharmonic, head, pitchLabel, voiceBeats} from './scoreDraft'
import type {SpessaEngine} from '../player/SpessaEngine'

const labels=['Tròn','Trắng','Đen','Đơn','Kép','Tam','Tứ']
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

export type Guard=(action:()=>void)=>void
const passthrough:Guard=action=>action()
export const DraftGuard=createContext({current:passthrough})
type Controls={
  selection:string;range:string[];original:boolean
  edit:(id:string,extend:boolean)=>void
  dragPitch:(id:string,delta:number,commit:boolean)=>void
}
type Props={
  score:Score
  apiKey:string
  saving:(busy:boolean)=>void
  replace:(score:Score)=>Promise<void>
  listen:(value:Parameters<SpessaEngine['preview']>[0])=>void
  children:(view:Score,controls:Controls)=>ReactNode
}
type Step={edits:ScoreEdit[];before:number;after:number}
type Confirm={kind:'restore'|'discard'|'leave'|'reload';action?:()=>void}
const dynamics=['pp','p','mp','mf','f','ff'] as const
const articulations=['staccato','accent','tenuto'] as const
const accidentals=['sharp','flat','natural'] as const

export default function HitlSplitEditor({score,apiKey,saving,replace,listen,children}:Props) {
  const guard=useContext(DraftGuard)
  const [base,setBase]=useState(score)
  const [steps,setSteps]=useState<Step[]>([])
  const [checkpoint,mark]=useState<Step[]>([])
  const [commitOrder,setOrder]=useState<string[]>([])
  const [future,setFuture]=useState<Step[]>([])
  const edits=useMemo(()=>steps.flatMap(s=>s.edits),[steps])
  let common=0
  while(common<steps.length && steps[common]===checkpoint[common]) common++
  const count=steps.length+checkpoint.length-2*common
  const draft=useMemo(()=>draftView(base,edits),[base,edits])
  const view=count?draft:score
  // Keep the session IDs for replay even after the sanitizer renumbers notes.
  const items=useMemo(()=>{
    if(count || base===score) return draft.meta.editor!
    const saved=score.meta.editor!
    const byId=new Map(commitOrder.map((id,i)=>[id,saved[i]]))
    return draft.meta.editor!.map((source,i)=>{
      const row=byId.get(source.note_id)??saved[i]
      return {...row,note_id:source.note_id,chord_head:head(source)}
    })
  },[count,base,draft,score,commitOrder])
  const [selected,select]=useState(0)
  const [anchor,setAnchor]=useState<number>()
  const [verse,setVerse]=useState(items[0]?.lyrics[0]?.verse??'1')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [conflict,setConflict]=useState(false)
  const [ratio,resizePanes]=useDimension('split',45,20,80)
  const [original,setOriginal]=useState(false)
  const [lyricsOpen,openLyrics]=useState(false)
  const [confirm,ask]=useState<Confirm>()
  const modal=usePresence(confirm)
  const lyricMenu=usePresence(lyricsOpen)
  const lyricBox=useRef<HTMLDivElement>(null)
  const root=useRef<HTMLElement>(null)
  const input=useRef<HTMLInputElement>(null)
  const sequence=useRef(0)
  const inFlight=useRef(false)
  const warnings=useMemo(()=>{
    const bars=new Map<string,number>()
    items.forEach((e,i)=>{
      if(!bars.has(e.measure_id) && (e.rhythm_warning || e.lyrics.some(l=>l.text_warning))) bars.set(e.measure_id,i)
    })
    return [...bars.values()]
  },[items])
  const index=clamp(selected,0,items.length-1)
  const item=items[index]
  const line=item?.lyrics.find(l=>l.verse===verse)
  const version=score.sync.score_version
  const locked=busy || conflict
  const range=useMemo(()=>items.slice(Math.min(anchor??index,index),Math.max(anchor??index,index)+1),[items,index,anchor])
  const group=useMemo(()=>item?items.filter(r=>head(r)===head(item)):[],[items,item])
  const chord=group.length>1
  const pitch=item?.pitch
  const note_id=item?.note_id
  const bar=score.timing.bars.find(b=>b.number===item?.measure)
  const meter=item && item.meter_q!==null?voiceBeats(items,item,bar?.count??4):undefined
  const duration=item?.duration_q
  const dot=dotted.indexOf(duration)
  const basic=dot>=0?durations[dot]:duration

  function reset(next:Score) {
    setBase(next);setSteps([]);setFuture([]);mark([]);setOrder([])
    select(0);setAnchor(undefined);openLyrics(false)
    setError('');setConflict(false)
  }
  async function save(mode:'save'|'restore'|'reload'='save') {
    if(inFlight.current || (mode==='save' && (!count || conflict))) return false
    inFlight.current=true
    setBusy(true);saving(true);setError('')
    try {
      const client=new Sheet2MidiClient(apiBase,apiKey)
      if(mode==='reload') {
        const latest=await loadScore(score.id,new AbortController().signal,apiKey)
        reset(latest)
        await replace(latest)
      } else {
        const payload=base===score?edits:{base_version:base.sync.score_version,edits}
        const data=mode==='restore'?await client.restoreScore(score.id,version):await client.patchScore(score.id,version,payload)
        const next=prepareScore(score.id,score.base,data.sync,data.timeline,data.mei,
          Uint8Array.from(atob(data.midi),c=>c.charCodeAt(0)).buffer)
        await replace(next)
        if(mode==='restore' || next.meta.editor?.length!==items.length) reset(next)
        else {mark(steps);setOrder(data.session_ids??[])}
      }
      return true
    } catch(e) {
      const detail=e instanceof JobRequestError?e.detail:null
      if(detail?.code==='E404') setConflict(true)
      setError(detail?.code==='E404'?'Bản nhạc đã được sửa ở cửa sổ khác.':
        detail?.technical_detail || (e instanceof Error?e.message:'Không lưu được thay đổi.'))
      return false
    } finally {inFlight.current=false;setBusy(false);saving(false)}
  }
  useLayoutEffect(()=>{
    guard.current=action=>{
      if(inFlight.current) return
      if(count) ask({kind:'leave',action})
      else action()
    }
    return ()=>{guard.current=passthrough}
  },[guard,count])
  useEffect(()=>{
    if(!count && !busy) return
    function warn(e:BeforeUnloadEvent) {e.preventDefault();e.returnValue=true}
    window.addEventListener('beforeunload',warn)
    return ()=>window.removeEventListener('beforeunload',warn)
  },[count,busy])
  function discard() {
    reset(score)
    ask(undefined)
    confirm?.action?.()
  }
  async function accept() {
    if(!confirm) return
    const ok=await save(confirm.kind==='restore'?'restore':confirm.kind==='reload'?'reload':'save')
    if(ok) {ask(undefined);confirm.action?.()}
  }
  function travel(back:boolean) {
    if(locked) return
    const step=(back?steps:future).at(-1)
    if(!step) return
    setSteps(back?steps.slice(0,-1):[...steps,step])
    setFuture(back?[...future,step]:future.slice(0,-1))
    select(back?step.before:step.after);setAnchor(undefined);setError('')
  }
  function queue(changes:ScoreEdit|ScoreEdit[],after=index) {
    if(locked) return
    const batch=Array.isArray(changes)?changes:[changes]
    if(!batch.length) return
    const prev=steps.at(-1)
    const first=batch[0],last=prev?.edits[0]
    const typing=first.op==='UPDATE_LYRIC' && last?.op==='UPDATE_LYRIC' && first.note_id===last.note_id &&
      first.verse===last.verse && prev!==checkpoint.at(-1)
    if(edits.length+batch.length-Number(typing)>4096) {
      setError('Phiên đã đạt 4096 lệnh. Lưu rồi mở lại chế độ Sửa để tiếp tục.')
      return
    }
    setSteps([...(typing?steps.slice(0,-1):steps),{edits:batch,before:index,after}])
    setFuture([]);select(after);setError('')
    if(after!==index) setAnchor(undefined)
  }
  function focus(i:number,verseId?:string,extend=false) {
    if(locked || !items[i]) return
    setAnchor(extend?anchor??index:undefined)
    select(i)
    setVerse(verseId??items[i].lyrics[0]?.verse??'1')
    openLyrics(!!verseId)
    if(verseId) requestAnimationFrame(()=>input.current?.focus())
    else root.current?.focus({preventScroll:true})
  }
  function edit(id:string,extend:boolean) {
    const exact=items.findIndex(e=>e.mei_xml_id===id || e.lyrics.some(l=>l.mei_syl_id===id))
    if(exact>=0) return focus(exact,items[exact].lyrics.find(l=>l.mei_syl_id===id)?.verse,extend)
    const measure=items.findIndex(e=>e.measure_id===id && e.rhythm_warning)
    focus(measure>=0?measure:items.findIndex(e=>e.measure_id===id),undefined,extend)
  }
  function dragPitch(id:string,delta:number,commit:boolean) {
    const i=items.findIndex(r=>r.mei_xml_id===id)
    const r=items[i]
    if(locked || r?.pitch==null) return
    const value=clamp(r.pitch+delta,12,127)
    if(!commit) listen(value)
    else if(value!==r.pitch) {
      setAnchor(undefined);openLyrics(false)
      queue({op:'UPDATE_PITCH',note_id:r.note_id,pitch:value},i)
    }
  }
  function shift(delta:number) {
    if(locked) return
    const changes=range.flatMap(r=>r.pitch==null?[]:[{op:'UPDATE_PITCH' as const,note_id:r.note_id,
      pitch:clamp(r.pitch+delta,12,127)}].filter(c=>c.pitch!==r.pitch))
    if(changes.length) {listen(changes.at(-1)!.pitch);queue(changes)}
  }
  function resize(i:number) {
    const unique=new Map(range.filter(r=>!r.grace && r.duration_q!==durations[i]).map(r=>[head(r),r]))
    queue([...unique.values()].map(r=>({op:'UPDATE_DURATION',note_id:r.note_id,duration_q:durations[i]})))
  }
  function spell(which?:typeof accidentals[number]) {
    if(locked || pitch==null) return
    if(!which) {
      if(!enharmonic(item)) return setError('Nốt này không có cách viết đồng âm bằng dấu đơn.')
      queue({op:'ENHARMONIC',note_id});listen(pitch)
    } else {
      const value=accidentalPitch(item,{sharp:1,flat:-1,natural:0}[which])
      if(value<12 || value>127 || !Number.isInteger(value)) return setError('Cao độ ngoài phạm vi.')
      queue({op:'SET_ACCIDENTAL',note_id,accidental:which});listen(value)
    }
  }
  function insert(op:'INSERT_NOTE'|'INSERT_REST'|'ADD_CHORD_MEMBER') {
    const new_id='draft_'+(++sequence.current)
    const after=items.indexOf(group.at(-1)!)+1
    if(op==='ADD_CHORD_MEMBER') {
      const value=[4,3,7,5,12,-3,-4,-7,-12,1,-1].map(d=>pitch!+d).find(p=>p>=12 && p<=127 && !group.some(m=>m.pitch===p))
      if(!value) return setError('Chọn một nốt khác trong hợp âm.')
      listen(value);queue({op,note_id,new_id,pitch:value},after)
    } else {
      const duration_q=durations.includes(basic)?duration:'1'
      if(op==='INSERT_NOTE') {listen(pitch??60);queue({op,note_id,new_id,pitch:pitch??60,duration_q},after)}
      else queue({op,note_id,new_id,duration_q},after)
    }
  }
  function move(to:number) {
    const both=(item.staves??1)>1
    const staff=both?to:Number(item.staff)
    let voice=to
    if(both) {
      if(Number(item.staff)===staff) return
      const occupied=new Set(items.filter(r=>r.measure_id===item.measure_id && r.part_id===item.part_id && +r.staff===staff).map(r=>+r.voice))
      voice=staff===1?1:5
      while(occupied.has(voice)) voice++
    } else if(+item.voice===voice) return
    queue({op:'MOVE_VOICE',note_id,staff,voice})
  }
  function toggleRest() {
    if(chord || item.grace || (pitch==null && !item.rest)) return
    openLyrics(false)
    queue({op:'TOGGLE_REST',note_id,pitch:item.rest?60:undefined})
    if(item.rest) listen(60)
  }
  const canDelete=!!item && (chord || (!item.grace && (item.rest?items.some(r=>r.measure_id===item.measure_id &&
    r.part_id===item.part_id && r!==item):pitch!=null)))
  function remove() {
    if(locked || !canDelete) return
    openLyrics(false)
    if(chord || item.rest) queue({op:'DELETE_EVENT',note_id},Math.max(0,index-1))
    else toggleRest()
  }
  function jump(step:number) {
    const here=warnings.findIndex(i=>items[i].measure_id===item.measure_id)
    const next=here>=0?warnings[(here+step+warnings.length)%warnings.length]:
      step>0?warnings.find(i=>i>index)??warnings[0]:[...warnings].reverse().find(i=>i<index)??warnings.at(-1)
    if(next!==undefined) focus(next)
  }
  useLayoutEffect(()=>{
    if(!lyricsOpen) return
    const pane=root.current!.querySelector('.viewport')!
    const menu=lyricBox.current!.querySelector<HTMLElement>('.lyricMenu')!
    function position() {
      const target=document.getElementById(line?.mei_syl_id||item.mei_xml_id)
      if(!target) return
      const rect=(target.querySelector('.notehead')??target).getBoundingClientRect()
      const bounds=pane.getBoundingClientRect()
      const y=rect.bottom+12+menu.offsetHeight<bounds.bottom?rect.bottom+12:rect.top-menu.offsetHeight-12
      menu.style.left=clamp(rect.left+rect.width/2-menu.offsetWidth/2,6,innerWidth-menu.offsetWidth-6)+'px'
      menu.style.top=clamp(y,bounds.top,bounds.bottom-menu.offsetHeight)+'px'
    }
    const observer=new MutationObserver(position)
    observer.observe(pane,{subtree:true,childList:true})
    position()
    pane.addEventListener('scroll',position)
    window.addEventListener('resize',position)
    return ()=>{
      observer.disconnect()
      pane.removeEventListener('scroll',position)
      window.removeEventListener('resize',position)
    }
  },[lyricsOpen,item?.mei_xml_id,line?.mei_syl_id])
  function hear() {
    if(!bar) return
    if(!count) return listen(bar)
    listen(audition(items,item,score,bar.tick))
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
      if(!item || e.defaultPrevented || e.isComposing || document.querySelector('dialog[open]')) return
      const target=e.target as Element
      const key=e.key.toLowerCase()
      const ctrl=e.ctrlKey||e.metaKey
      if(ctrl && key==='s') {e.preventDefault();void save();return}
      if(e.key==='Escape' && lyricsOpen) {openLyrics(false);root.current?.focus();return}
      if(locked || target.closest('input,select,textarea,[contenteditable],.popup,.splitter') ||
        document.querySelector('.popup[data-exit=false]:not(.lyricMenu)')) return
      if(e.altKey) {
        if(!['1','2'].includes(key)) return
        move(+key)
      } else if(ctrl) {
        if(key==='z') travel(!e.shiftKey)
        else if(key==='l' && !item.rest) focus(index,verse)
        else return
      } else if(key==='arrowup' || key==='arrowdown') shift((key==='arrowup'?1:-1)*(e.shiftKey?12:1))
      else if(key==='arrowleft' || key==='arrowright') focus(index+(key==='arrowleft'?-1:1))
      else if(/^[1-7]$/.test(key)) resize(+key-1)
      else if(key==='t' && pitch!=null && !item.grace) queue({op:'TOGGLE_TIE',note_id})
      else if(key==='delete' || key==='backspace') remove()
      else if(key==='.' && !item.grace && durations.includes(basic)) queue({op:'TOGGLE_DOT',note_id})
      else if(key==='e') spell()
      else if(key===' ') {if(!e.repeat) hear()}
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown',shortcut)
    return ()=>window.removeEventListener('keydown',shortcut)
  })
  if(!item) return <p>Không còn nốt để sửa.</p>
  const source=(lyricsOpen && line?.source) || item.source || line?.source
  const status=busy?'Đang lưu…':count?'Chưa lưu':'Đã lưu · v'+version
  return <section className="hitl" ref={root} tabIndex={-1} data-version={version}>
    <div className="editBar" role="toolbar" aria-label="Sửa bản nhạc">
      <div className="editGroup">
        <button disabled={locked || !index} data-tooltip aria-label="Nốt trước" onClick={()=>focus(index-1)}><ChevronLeft/></button>
        <strong>Ô {item.measure} · Bè {item.voice}</strong>
        <button disabled={locked || index===items.length-1} data-tooltip aria-label="Nốt sau" onClick={()=>focus(index+1)}><ChevronRight/></button>
        {meter && <span className="beatMeter" data-state={meter.state}
          aria-label={{full:'Đủ phách',short:'Thiếu phách',over:'Dư phách'}[meter.state]}>{meter.value} / {bar?.count??4} phách</span>}
        {!!warnings.length && <div className="issues">
          <TriangleAlert size={14}/>{warnings.length} cảnh báo
          <button data-tooltip aria-label="Cảnh báo trước" disabled={locked} onClick={()=>jump(-1)}>Trước</button>
          <button data-tooltip aria-label="Cảnh báo sau" disabled={locked} onClick={()=>jump(1)}>Sau</button>
        </div>}
      </div>
      <div className="editGroup">
        <button data-tooltip aria-label="Giảm nửa cung" disabled={locked || !range.some(r=>r.pitch!=null && r.pitch>12)} onClick={()=>shift(-1)}><ArrowDown/></button>
        <b>{range.length>1?range.length+' nốt':pitchLabel(item)}</b>
        <button data-tooltip aria-label="Tăng nửa cung" disabled={locked || !range.some(r=>r.pitch!=null && r.pitch<127)} onClick={()=>shift(1)}><ArrowUp/></button>
        <div className="accidentals">
          {accidentals.map((a,i)=><button disabled={locked || pitch==null} key={a} onClick={()=>spell(a)}
            aria-label={['Thăng','Giáng','Bình'][i]}>{['♯','♭','♮'][i]}</button>)}
        </div>
        <button disabled={locked || pitch==null} data-tooltip aria-label="Đổi đồng âm (E)" onClick={()=>spell()}>E</button>
      </div>
      <div className="editGroup">
        <div className="durations">{durations.map((q,i)=><button key={q} disabled={locked || range.every(r=>r.grace)}
          data-tooltip aria-label={labels[i]} aria-pressed={basic===q} onClick={()=>resize(i)}>
          <DurationIcon index={i}/><small>{i+1}</small></button>)}</div>
        <button className="dot" disabled={locked || item.grace || !durations.includes(basic)} aria-label="Chấm dôi"
          aria-pressed={dot>=0} onClick={()=>queue({op:'TOGGLE_DOT',note_id})}>.</button>
      </div>
      <div className="editGroup">
        <button disabled={locked} onClick={()=>insert('INSERT_NOTE')}>+ Nốt</button>
        <button disabled={locked} onClick={()=>insert('INSERT_REST')}>+ Lặng</button>
        <button disabled={locked || pitch==null || item.grace} onClick={()=>queue({op:'TOGGLE_TIE',note_id})}>Nối nốt</button>
        <button data-tooltip="Xóa sự kiện" aria-label={chord?'Xóa nốt hợp âm':item.rest?'Xóa lặng':'Xóa thành lặng'}
          disabled={locked || !canDelete} onClick={remove}><Trash2/></button>
        <div ref={lyricBox}>
          <button aria-expanded={lyricsOpen} disabled={item.rest || locked} onClick={()=>{
            if(lyricsOpen) openLyrics(false)
            else focus(index,verse)
          }}>Sửa lời</button>
          {lyricMenu.content && <AnimatedPopover className="popup lyricMenu" {...lyricMenu.props}>
            {!!item.lyrics.length && <SelectDropdown aria-label="Lời" value={verse} onChange={e=>setVerse(e.target.value)}>
              {item.lyrics.map(l=><option key={l.verse} value={l.verse}>Lời {l.verse}</option>)}
            </SelectDropdown>}
            <input aria-label="Sửa lời" placeholder="Sửa lời…" ref={input} value={line?.text??''} readOnly={locked}
              maxLength={1024} onKeyDown={e=>{
                if(e.key!==' ' || e.nativeEvent.isComposing || e.shiftKey) return
                e.preventDefault()
                const next=items.findIndex((r,i)=>i>index && !r.rest && !r.grace && r.part_id===item.part_id &&
                  r.voice===item.voice && r.staff===item.staff && head(r)!==head(item))
                if(next>=0) {focus(next,verse);requestAnimationFrame(()=>input.current?.select())}
              }} onChange={e=>queue({op:'UPDATE_LYRIC',note_id,text:e.target.value,verse})}/>
            <button data-tooltip aria-label="Đóng lời" onClick={()=>openLyrics(false)}><X/></button>
          </AnimatedPopover>}
        </div>
      </div>
      <div className="editGroup history">
        <button data-tooltip aria-label="Undo (Ctrl+Z)" disabled={locked || !steps.length} onClick={()=>travel(true)}><Undo2/></button>
        <button data-tooltip aria-label="Redo (Ctrl+Shift+Z)" disabled={locked || !future.length} onClick={()=>travel(false)}><Redo2/></button>
        <button data-tooltip="Nghe thử ô hiện tại" aria-label="Nghe ô" disabled={!bar} onClick={hear}><Volume2/>Nghe ô</button>
        <small role="status" data-saving={busy || !!count}>{status}</small>
        <button className="saveDraft" data-tooltip="Lưu (Ctrl+S)" aria-label={count?`Lưu · ${count}`:'Lưu'} disabled={locked || !count} onClick={()=>void save()}>
          <Save/>Lưu{count?' · '+count:''}</button>
        <button disabled={busy || !count} onClick={()=>ask({kind:'discard'})}>Hủy nháp</button>
      </div>
      <div className="inspector">
        <div className="editGroup">
          <button disabled={locked} onClick={()=>move(1)} data-tooltip aria-label="Chuyển tay hoặc bè (Alt+1)">{(item.staves??1)>1?'Tay 1':'Bè 1'}</button>
          <button disabled={locked} onClick={()=>move(2)} data-tooltip aria-label="Chuyển tay hoặc bè (Alt+2)">{(item.staves??1)>1?'Tay 2':'Bè 2'}</button>
          {chord && group.map(r=><button className="member" key={r.note_id} disabled={locked}
            aria-pressed={r===item} onClick={()=>focus(items.indexOf(r))}>{pitchLabel(r)}</button>)}
          <button data-tooltip="Chồng thêm nốt" aria-label="+ Hợp âm" disabled={locked || pitch==null} onClick={()=>insert('ADD_CHORD_MEMBER')}>+ Hợp âm</button>
          <button disabled={locked || chord || item.grace || (pitch==null && !item.rest)} onClick={toggleRest}>
            {item.rest?'Đổi thành nốt':'Đổi thành lặng'}</button>
        </div>
        <div className="editGroup">
          {articulations.map((a,i)=><button key={a} aria-label={a} data-tooltip className="artic"
            aria-pressed={item.articulations?.includes(a)??false} disabled={locked || pitch==null}
            onClick={()=>queue({op:'TOGGLE_ARTICULATION',note_id,articulation:a})}>{['•','>','–'][i]}</button>)}
          <SelectDropdown aria-label="Cường độ" value={item.dynamic??''} disabled={locked || pitch==null}
            onChange={e=>queue({op:'SET_DYNAMIC',note_id,dynamic:dynamics.find(d=>d===e.target.value)??null})}>
            <option value="">Cường độ</option>{dynamics.map(d=><option key={d}>{d}</option>)}
          </SelectDropdown>
        </div>
        <div className="editGroup layoutTools">
          <button aria-pressed={original} onClick={()=>setOriginal(!original)}>Bố cục: {original?'Theo dòng gốc':'Tự động'}</button>
          <button disabled={version<2 || busy || conflict} onClick={()=>ask({kind:'restore'})}><History/>Khôi phục gốc</button>
        </div>
      </div>
    </div>
    {error && <div role="alert">{error} {conflict && <button onClick={()=>ask({kind:'reload'})}>Tải bản mới</button>}
      <button aria-label="Đóng thông báo" onClick={()=>setError('')} disabled={conflict}><X/></button></div>}
    {modal.content && <AnimatedModal className="jobPanel cacheConfirm draftConfirm" aria-label="Xác nhận thay đổi" {...modal.props}
      onCancel={e=>{e.preventDefault();if(!busy) ask(undefined)}}>
      <h2>{{leave:'Bạn có thay đổi chưa lưu',restore:'Khôi phục sheet gốc?',discard:'Hủy bản nháp?',reload:'Tải phiên bản mới?'}[modal.content.kind]}</h2>
      <p>{modal.content.kind==='restore'?'Tạo phiên bản mới từ bản gốc v0. Bản nháp hiện tại sẽ bị bỏ.':
        count+' thay đổi chưa lưu sẽ bị mất nếu bỏ bản nháp.'}</p>
      {error && <p role="alert">{error}</p>}
      <div className="row">
        <button disabled={busy} onClick={()=>ask(undefined)}>Hủy</button>
        {['discard','leave'].includes(modal.content.kind) && <button className="danger" disabled={busy} onClick={discard}>Bỏ thay đổi</button>}
        {modal.content.kind!=='discard' && <button className="saveDraft" disabled={busy || (conflict && modal.content.kind==='leave')} onClick={accept}>
          {busy?'Đang xử lý…':modal.content.kind==='leave'?'Lưu & thoát':modal.content.kind==='reload'?'Tải bản mới':'Khôi phục gốc'}</button>}
      </div>
    </AnimatedModal>}
    <div className="editPanes" style={{'--split':ratio+'%'} as React.CSSProperties}>
      {source && <><Preview base={score.base} apiKey={apiKey} region={source}/>
        <Splitter ratio={ratio} resize={resizePanes}/></>}
      {children(view,{selection:item.mei_xml_id,range:anchor===undefined?[]:range.map(r=>r.mei_xml_id),original,edit,dragPitch})}
    </div>
  </section>
}
