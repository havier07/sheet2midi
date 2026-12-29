import { clamp, upper, type Score, type Interval } from './score.ts'

export const keyboard = 48
export const ruler = 21
export type RollNote = Interval & {channel:number; color:string}
export interface RollView {
  width:number; height:number; dpr:number; zoomX:number; zoomY:number; pan:number
  hidden:number[]; transpose:number
}
export interface RollFrame { ms:number; left:number }
export type RollData = ReturnType<typeof rollData>
export type RollMessage = {canvas:OffscreenCanvas; data:RollData} | {view:RollView} | RollFrame

// Per-key segment tree. A sustained note can't force a scan through every
// shorter note between its attack and the left edge of the viewport.
export function lane(notes:RollNote[]) {
  notes.sort((a,b)=>a.start_ms-b.start_ms)
  const size = 2 ** Math.ceil(Math.log2(Math.max(1,notes.length)))
  const ends = new Float64Array(2*size)
  notes.forEach((n,i)=>{ ends[size+i] = n.end_ms })
  for (let i=size-1; i>0; --i) ends[i] = Math.max(ends[i*2],ends[i*2+1])
  return {notes,ends,size}
}

export function visible(row:ReturnType<typeof lane>, left:number, right:number, draw:(n:RollNote)=>void) {
  function visit(node:number, i:number, width:number) {
    if (row.ends[node]<=left || i>=row.notes.length || row.notes[i].start_ms>=right) return
    if (width===1) { draw(row.notes[i]); return }
    visit(2*node,i,width/2)
    visit(2*node+1,i+width/2,width/2)
  }
  visit(1,0,row.size)
}

export function rollData({tracks,sync,timing}:Score) {
  const colors = new Map(tracks.map(t=>[t.channel,t.color]))
  const rows = new Map<number,RollNote[]>()
  let low=127, high=0
  for (const {pitch,start_ms,end_ms,channel_abs:channel} of sync.events) {
    low=Math.min(low,pitch)
    high=Math.max(high,pitch)
    // Drums stay on their original row when the other instruments transpose.
    const key = channel%16===9 ? pitch+128 : pitch
    if (!rows.has(key)) rows.set(key,[])
    rows.get(key)!.push({start_ms,end_ms,channel,color:colors.get(channel) ?? '#008976'})
  }
  if (!rows.size) { low=54; high=66 }
  return {
    rows:[...rows].map(([key,notes])=>({pitch:key%128, drum:key>=128, ...lane(notes)})),
    low,high, duration:timing.duration, beats:timing.beats,
    bars:timing.bars.map(({number,ms})=>({number,ms}))
  }
}

export function jumps({timing:{bars},sync}:Score) {
  const marks = bars.flatMap(b=>b.marks?.map(label=>({ms:b.ms,label:label.replace(/^\[|\]$/g,'')})) ?? [])
  if (marks.length) return marks
  if (bars.length>1) return bars.filter((_,i)=>i%Math.ceil(bars.length/16)===0)
    .map(b=>({ms:b.ms,label:'Ô '+b.number}))
  const attacks=[...new Set(sync.events.map(e=>e.start_ms))].sort((a,b)=>a-b)
  return attacks.filter((_,i)=>i%Math.ceil(attacks.length/16)===0)
    .map((ms,i)=>({ms,label:'Mốc '+(i+1)}))
}

export function geometry(data:RollData,v:RollView) {
  const span = Math.max(1,Math.min(data.duration,data.bars.length===1 ? data.duration : 12000)/v.zoomX)
  const scale = Math.max(1,v.width-keyboard)/span
  const height = v.height-ruler
  const row = Math.min(15,height/Math.max(12,data.high-data.low+5))*v.zoomY
  const center = (data.high+data.low)/2 + v.pan
  const y = (pitch:number)=>ruler+height/2+(center-pitch-.5)*row
  const leftAt = (ms:number)=>clamp(ms-span*.3,0,Math.max(0,data.duration-span))
  return {span,scale,row,y,leftAt}
}

type Context = CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D
const black = new Set([1,3,6,8,10])
const at = (t:{ms:number})=>t.ms
export function render(ctx:Context,data:RollData,v:RollView,{ms,left}:RollFrame) {
  const {width:w,height:h,dpr,hidden,transpose} = v
  if (w<=keyboard || h<=ruler) return
  const {span,scale,row,y} = geometry(data,v)
  const right = left+span
  const x = (time:number)=>keyboard+(time-left)*scale
  const canvas = ctx.canvas
  if (canvas.width!==Math.round(w*dpr)) canvas.width=Math.round(w*dpr)
  if (canvas.height!==Math.round(h*dpr)) canvas.height=Math.round(h*dpr)
  ctx.setTransform(dpr,0,0,dpr,0,0)
  ctx.fillStyle='#242831'
  ctx.fillRect(0,0,w,h)
  ctx.font='11px sans-serif'
  ctx.textBaseline='middle'
  ctx.save()
  ctx.beginPath()
  ctx.rect(keyboard,ruler,w-keyboard,h-ruler)
  ctx.clip()
  for (let p=0;p<=127;p++) {
    const top=y(p)
    if (top>=h || top+row<ruler) continue
    if (black.has(p%12)) { ctx.fillStyle='#1e2129'; ctx.fillRect(keyboard,top,w,row) }
    if (p%12===0) { ctx.fillStyle='#434853'; ctx.fillRect(keyboard,top+row-1,w,1) }
  }
  ctx.fillStyle='#363b45'
  for (let i=upper(data.beats,left,at);i<data.beats.length && data.beats[i].ms<right;i++)
    ctx.fillRect(Math.round(x(data.beats[i].ms)),ruler,1,h)
  const active = new Map<number,string>()
  for (const lane of data.rows) {
    const p=lane.pitch+(lane.drum?0:transpose)
    const top=y(p)
    if (top>=h || top+row<ruler) continue
    visible(lane,left,right,n=>{
      if (hidden.includes(n.channel)) return
      const a=x(n.start_ms), length=Math.max(2,(n.end_ms-n.start_ms)*scale-1)
      const on=n.start_ms<=ms && ms<n.end_ms
      ctx.fillStyle=n.color
      ctx.fillRect(a,top,length,Math.max(1,row-1))
      if (on) {
        active.set(p,n.color)
        ctx.fillStyle='#ffffff66'
        ctx.fillRect(a,top,length,row-1)
        ctx.fillStyle='#fff'
        ctx.fillRect(a,top,length,1)
      }
    })
  }
  ctx.restore()
  ctx.fillStyle='#181b21'
  ctx.fillRect(0,0,w,ruler)
  let nextLabel=keyboard
  for (let i=Math.max(0,upper(data.bars,left,at)-1);i<data.bars.length && data.bars[i].ms<right;i++) {
    const bar=data.bars[i], pos=Math.round(x(bar.ms))
    ctx.fillStyle='#ffffff38'
    if (pos>=keyboard) ctx.fillRect(pos,0,1,h)
    if (Math.max(keyboard,pos)<nextLabel) continue
    ctx.fillStyle='#c7cdd7'
    ctx.fillText(bar.number,Math.max(pos,keyboard)+6,11)
    nextLabel=Math.max(pos,keyboard)+40
  }
  ctx.save()
  ctx.beginPath()
  ctx.rect(0,ruler,keyboard,h-ruler)
  ctx.clip()
  for (let p=0;p<=127;p++) {
    const top=y(p), sharp=black.has(p%12)
    if (top>=h || top+row<ruler) continue
    ctx.fillStyle='#e0e4ea'
    ctx.fillRect(0,top,keyboard-1,row)
    if (!sharp) { ctx.fillStyle='#9aa3af'; ctx.fillRect(0,top+row-1,28,1) }
    if (sharp || active.has(p)) {
      ctx.fillStyle=active.get(p) ?? '#15181e'
      ctx.fillRect(0,top,sharp ? 28 : keyboard-1,row)
    }
    if (p%12===0 && row>=3) {
      ctx.fillStyle=active.has(p)?'#fff':'#232530'
      ctx.fillText('C'+(p/12-1),30,top+row*.5)
    }
  }
  ctx.restore()
  const pos=clamp(x(ms),keyboard,w-2)
  ctx.fillStyle='#91ffe0'
  ctx.fillRect(pos,0,2,h)
  ctx.beginPath()
  ctx.moveTo(pos-4,0); ctx.lineTo(pos+6,0); ctx.lineTo(pos+1,7); ctx.fill()
}
