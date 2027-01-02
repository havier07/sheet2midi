import { useEffect, useRef, useState } from 'react'
import { Check, HardDrive, Pencil, Trash2, X } from 'lucide-react'
import { apiBase } from '../apiBase'
import { AnimatedPopover, AnimatedModal } from './Motion'
import { usePresence } from './usePresence'
import { ModernCheckbox } from './ToggleSwitch'
import { SelectDropdown } from './SelectDropdown'
import { Filename } from './Filename'
import type { ExportFormat } from '../sdk/sheet2midiClient'

export type Saved={
  job_id:string;title:string;filename:string;source_type:string;page_count:number|null;page_range:string
  disk_bytes:number;created_at:string;updated_at:string;version:number;is_stale:boolean;renamed:boolean
}
type Listing={items:Saved[];total_bytes:number;export_formats?:ExportFormat[]}
type Removal={items:Saved[];scope?:'stale'|'all'}
const size=(n:number)=>(n/1048576).toFixed(2)+' MB'
const fold=(s:string)=>s.normalize('NFC').toLocaleLowerCase('vi')
const filters=['Tất cả','OMR','Ký pháp','Đã sửa','Bản cũ']
const byFilter=(s:Saved,i:number)=>[true,s.source_type==='OMR',s.source_type!=='OMR',s.version>1,s.is_stale][i]
const date=new Intl.DateTimeFormat('vi-VN',{dateStyle:'medium'})

export function ScoreLibrary({apiKey,id,pieces,visible,close,choose,openSaved,rename,guard}:{
  guard:(action:()=>void)=>void
  apiKey:string;id:string;pieces:Record<string,string>;visible:boolean;close:()=>void;choose:(id:string)=>void
  openSaved:(item?:Saved,formats?:ExportFormat[])=>void;rename:(title:string)=>void
}) {
  const menu=usePresence(visible)
  const [manager,manage]=useState(false)
  const modal=usePresence(manager)
  const browsing=visible||manager
  const [removal,ask]=useState<Removal>()
  const confirm=usePresence(removal)
  const [listing,setListing]=useState<Listing>({items:[],total_bytes:0})
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  const [query,search]=useState('')
  const [filter,apply]=useState(0)
  const [order,sort]=useState('recent')
  const [selected,select]=useState<string[]>([])
  const [edit,start]=useState('')
  const [draft,write]=useState('')
  const seq=useRef(0)
  const {items,total_bytes,export_formats}=listing
  const stale=items.filter(s=>s.is_stale)
  const matches=(s:string)=>fold(s).includes(fold(query.trim()))
  const shown=items.filter(s=>(matches(s.title)||matches(s.filename))&&(!manager||byFilter(s,filter)))
  if(manager && order==='size') shown.sort((a,b)=>b.disk_bytes-a.disk_bytes)
  if(manager && order==='name') shown.sort((a,b)=>a.title.localeCompare(b.title,'vi'))
  async function request(path:string,method='GET',title?:string) {
    const res=await fetch(apiBase+'/api/jobs/'+path,{method,cache:'no-store',
      headers:{...(apiKey?{'X-API-Key':apiKey}:{}),...(title?{'Content-Type':'application/json'}:{})},
      body:title?JSON.stringify({title}):undefined})
    if(!res.ok) throw Error(res.status===401?'Cần khóa API. Hãy nhập khóa trong phần Nhập bản nhạc.':
      res.status===409?'Bản nhạc đang bận hoặc thư mục không an toàn.':'Không thể cập nhật thư viện ('+res.status+').')
    return res.json()
  }
  async function refresh():Promise<Listing> {
    const n=++seq.current
    const data:Listing=await request('cache')
    if(n===seq.current) {
      setListing(data)
      const current=data.items.find(s=>s.job_id===id)
      if(current?.renamed) rename(current.title)
    }
    return data
  }
  useEffect(()=>{
    if(!browsing && pieces[id]) return
    fail('')
    if(visible) search('')
    void refresh().catch(e=>fail(e.message))
    return ()=>{seq.current++}
  },[browsing,id,apiKey])
  function load(s:Saved) {
    if(s.job_id===id) {manage(false);close();return}
    guard(()=>{manage(false);close();openSaved(s,export_formats)})
  }
  async function save(s:Saved) {
    if(busy||!draft.trim()) return
    wait(true);fail('')
    try {
      const updated=await request(s.job_id+'/meta','PATCH',draft.trim())
      if(s.job_id===id) rename(updated.title)
      start('')
      await refresh()
    } catch(e) {fail((e as Error).message)}
    finally {wait(false)}
  }
  async function remove() {
    if(!removal || busy) return
    wait(true);fail('')
    const removed=new Set<string>()
    try {
      const paths=removal.scope?['cache?scope='+removal.scope]:removal.items.map(s=>s.job_id)
      for(const path of paths) {
        const result=await request(path,'DELETE')
        for(const key of result.job_ids) removed.add(key)
      }
    } catch(e) {fail((e as Error).message)}
    let next=items.filter(s=>!removed.has(s.job_id))
    try {next=(await refresh()).items}
    catch(e) {
      setListing({...listing,items:next,total_bytes:next.reduce((n,s)=>n+s.disk_bytes,0)})
      fail((e as Error).message)
    }
    ask(undefined);select([]);wait(false)
    if(removed.has(id) || (removal.items.some(s=>s.job_id===id)&&!next.some(s=>s.job_id===id))) {
      const i=items.findIndex(s=>s.job_id===id)
      const following=items.slice(i+1).find(s=>next.some(n=>n.job_id===s.job_id))
      openSaved(following??next[0],export_formats)
    }
  }
  const input=<input type="search" aria-label="Tìm bản nhạc" placeholder="Tìm tên bài hoặc tệp…" value={query}
    onChange={e=>search(e.target.value)}/>
  const summary=items.length+' bài · '+size(total_bytes)
  const warning=error && <p role="alert">{error}</p>
  const chosen=items.filter(s=>selected.includes(s.job_id))
  return <>
    {menu.content && <AnimatedPopover className="popup library" {...menu.props}>
      {items.length>0 && input}
      <div className="libraryList">
        {warning}
        {shown.map(s=><div className="quickScore" key={s.job_id}>
          <button onClick={()=>load(s)}><Filename name={s.title}/>
            <small>{s.is_stale?'Bản cũ · ':s.version>1?'Đã sửa · ':''}{size(s.disk_bytes)}</small>
            {s.job_id===id && <Check/>}</button>
          <button data-tooltip aria-label={'Xóa '+s.title} className="danger" onClick={()=>ask({items:[s]})}><Trash2/></button>
        </div>)}
        <h2 className="menu-section-label">Bản nhạc mẫu</h2>
        {Object.entries(pieces).filter(([,name])=>matches(name)).map(([key,name])=>
          <button key={key} onClick={()=>choose(key)}><small>{key==='study'?'♫':key}</small>{name}{key===id && <Check/>}</button>)}
      </div>
      <button className="manage" onClick={()=>{close();manage(true);apply(0);select([]);start('')}}>
        <HardDrive/>Quản lý bộ đệm ({summary})</button>
    </AnimatedPopover>}
    {modal.content && <AnimatedModal className="jobPanel cacheManager" aria-label="Quản lý bộ đệm" {...modal.props}
      onCancel={e=>{e.preventDefault();if(!busy) manage(false)}}>
      <div className="row"><h2>Quản lý bộ đệm</h2><button data-tooltip aria-label="Đóng" disabled={busy} onClick={()=>manage(false)}><X/></button></div>
      <div className="summary"><HardDrive/>{summary} · {stale.length} bản cũ</div>
      <div className="row">{input}
        <SelectDropdown aria-label="Sắp xếp" value={order} onChange={e=>sort(e.target.value)}>
          <option value="recent">Mới nhất</option><option value="name">Tên A–Z</option>
          <option value="size">Dung lượng giảm dần</option>
        </SelectDropdown>
      </div>
      <div className="pills">{filters.map((f,i)=><button key={f} aria-pressed={filter===i} onClick={()=>apply(i)}>{f}</button>)}</div>
      {warning}
      <div className="savedList">
        {!shown.length && <p>{items.length?'Không có bản nhạc phù hợp.':'Chưa lưu bản nhạc nào.'}</p>}
        {shown.map(s=><div key={s.job_id} className="savedScore">
          <ModernCheckbox label={'Chọn '+s.title} checked={selected.includes(s.job_id)}
            change={on=>select(prev=>on?[...prev,s.job_id]:prev.filter(key=>key!==s.job_id))}/>
          <div className="scoreInfo">
            {edit===s.job_id?<form onSubmit={e=>{e.preventDefault();void save(s)}}>
              <input autoFocus aria-label="Tên bản nhạc" maxLength={160} value={draft} onChange={e=>write(e.target.value)}
                onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();start('')}}}/>
              <button disabled={!draft.trim()||busy}>Lưu</button><button type="button" onClick={()=>start('')}>Hủy</button>
            </form>:<strong><Filename name={s.title}/></strong>}
            <Filename name={s.filename}/>
            <small>{s.source_type}{s.page_count?' · '+s.page_count+' trang':''}{s.page_range?' ('+s.page_range+')':''} · {date.format(new Date(s.created_at))}</small>
          </div>
          <div className="badges">{size(s.disk_bytes)} <b>v{s.version}</b>
            {s.job_id===id && <b>Đang mở</b>}{s.is_stale && <em>Bản cũ</em>}</div>
          <div className="scoreActions">
            <button disabled={busy} onClick={()=>load(s)}>Mở</button>
            <button data-tooltip aria-label="Đổi tên" disabled={busy} onClick={()=>{start(s.job_id);write(s.title)}}><Pencil/></button>
            <button data-tooltip aria-label="Xóa" className="danger" disabled={busy} onClick={()=>ask({items:[s]})}><Trash2/></button>
          </div>
        </div>)}
      </div>
      <div className="cacheActions">
        <button disabled={busy||!chosen.length} onClick={()=>ask({items:chosen})}>Xóa đã chọn ({chosen.length})</button>
        {!!stale.length && <button disabled={busy} onClick={()=>ask({scope:'stale',items:stale})}>Dọn bản cũ</button>}
        <button className="danger" disabled={busy||!items.length} onClick={()=>ask({scope:'all',items})}>Xóa toàn bộ bộ đệm</button>
      </div>
    </AnimatedModal>}
    {confirm.content && <AnimatedModal className="jobPanel cacheConfirm" aria-label="Xác nhận xóa" {...confirm.props}
      onCancel={e=>{e.preventDefault();if(!busy) ask(undefined)}}>
      <h2>{confirm.content.scope==='all'?'Xóa toàn bộ bộ đệm?':confirm.content.scope==='stale'?'Dọn bản cũ?':'Xóa bản nhạc?'}</h2>
      <p>{confirm.content.items.length===1?'“'+confirm.content.items[0].title+'”':confirm.content.items.length+' bài'} và mọi phiên bản đã sửa sẽ bị xóa vĩnh viễn. Tệp gốc trên máy vẫn được giữ.</p>
      <div className="row"><button disabled={busy} onClick={()=>ask(undefined)}>Hủy</button>
        <button className="danger" disabled={busy} onClick={()=>{
          if(removal?.items.some(s=>s.job_id===id) || removal?.scope==='all') guard(remove)
          else void remove()
        }}>{busy?'Đang xóa…':'Xác nhận xóa'}</button></div>
    </AnimatedModal>}
  </>
}
