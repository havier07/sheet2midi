import { clamp, upper, type Score, type Interval } from './score.ts'

export const keyboard = 48
export const ruler = 21
export type RollNote = Interval & {channel:number; color:string}
export interface RollView {
  width:number; height:number; dpr:number; zoomX:number; zoomY:number; pan:number
  hidden:number[]; transpose:number; reduced?:boolean
}
export interface RollFrame { ms:number; left:number; held?:boolean; audition?:number }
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
  const maxNoteDuration=notes.reduce((max,n)=>Math.max(max,n.end_ms-n.start_ms),0)
  return {notes,ends,size,maxNoteDuration}
}

export function visible(row:ReturnType<typeof lane>, left:number, right:number, draw:(n:RollNote)=>void) {
  const bound=left-row.maxNoteDuration
  let lo=0,hi=row.notes.length
  while(lo<hi) {
    const mid=(lo+hi)>>>1
    if(row.notes[mid].start_ms<bound) lo=mid+1
    else hi=mid
  }
  // A very long tie can make the binary window large. Skip entire
  // expired subtrees even inside that window.
  function visit(node:number, i:number, width:number) {
    if (i+width<=lo || row.ends[node]<=left || i>=row.notes.length || row.notes[i].start_ms>=right) return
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
export const blackWidth=Math.round(keyboard*.62)
type Geometry=ReturnType<typeof geometry>
export function pianoKey(p:number,{row,y}:Geometry) {
  const sharp=black.has(p%12)
  const top=Math.round(y(p)),bottom=Math.round(y(p)+row)
  const from=black.has((p+1)%12)?Math.round(y(p)-row/2):top
  const to=black.has((p-1)%12)?Math.round(y(p)+1.5*row):bottom
  return {sharp,top,bottom,from,to}
}

export function pianoPitch(x:number,y:number,data:RollData,view:RollView) {
  if(x<0 || x>=keyboard || y<ruler || y>=view.height) return
  const g=geometry(data,view)
  const near=Math.round((g.y(0)-y)/g.row+.5)
  let white:number|undefined
  for(let p=Math.max(0,near-1);p<=Math.min(127,near+1);p++) {
    const k=pianoKey(p,g)
    if(y<k.from || y>=k.to) continue
    if(!k.sharp) white=p
    else if(x<blackWidth) return p
  }
  return white
}

function label(ctx:Context,p:number,g:Geometry,h:number) {
  if(g.row<6 || p%12 || p<24 || p>108) return
  const {from,to}=pianoKey(p,g)
  if(from<ruler || to>h) return
  ctx.font='600 '+clamp(Math.floor(g.row),6,10)+'px sans-serif'
  ctx.textBaseline='middle'
  ctx.fillStyle='#182434'
  ctx.fillText('C'+(p/12-1),blackWidth+2,(from+to)/2,keyboard-blackWidth-4)
}

function highlight(ctx:Context,p:number,g:Geometry,h:number,color:string) {
  if(p<0 || p>127) return
  const {sharp,top,bottom,from,to}=pianoKey(p,g)
  const fill=(x:number,w:number,a:number,b:number)=>{
    const start=Math.max(ruler,a)
    if(b>start) ctx.fillRect(x,start,w,b-start)
  }
  ctx.fillStyle=color
  if(sharp) {
    fill(0,blackWidth-1,top,bottom)
    ctx.fillStyle='#ffffff77'
    fill(0,blackWidth-2,top,top+1)
  } else {
    // Two rectangles leave the black key faces and their outlines intact.
    fill(0,blackWidth,top,bottom)
    fill(blackWidth,keyboard-blackWidth-1,from,to-1)
    label(ctx,p,g,h)
  }
}
const at = (t:{ms:number})=>t.ms
const backgrounds=new WeakMap<Context,{key:string;image:OffscreenCanvas|HTMLCanvasElement}>()
function background(ctx:Context,data:RollData,v:RollView) {
  const {width:w,height:h,dpr}=v
  const key=[w,h,dpr,v.pan,v.zoomY,data.high,data.low].join('/')
  const old=backgrounds.get(ctx)
  if(old?.key===key) return old.image
  const image=old?.image ?? (typeof OffscreenCanvas==='undefined'
    ? document.createElement('canvas') : new OffscreenCanvas(1,1))
  image.width=ctx.canvas.width
  image.height=ctx.canvas.height
  const bg=image.getContext('2d',{alpha:false}) as Context
  bg.setTransform(dpr,0,0,dpr,0,0)
  bg.fillStyle='#242831'
  bg.fillRect(0,0,w,h)
  bg.font='11px sans-serif'
  bg.textBaseline='middle'
  const g=geometry(data,v)
  function gradient(width:number,a:string,b:string) {
    const fill=bg.createLinearGradient?.(0,0,width,0)
    fill?.addColorStop(0,a)
    fill?.addColorStop(1,b)
    return fill??a
  }
  const white=gradient(keyboard,'#e2e8f0','#f8fafc')
  const ebony=gradient(blackWidth,'#374354','#0e1521')
  for(let p=0;p<128;p++) {
    const {sharp,top,bottom,from,to}=pianoKey(p,g)
    if(from>=h || to<ruler) continue
    if(sharp) {
      bg.fillStyle='#191e27'
      bg.fillRect(keyboard,top,w,bottom-top)
      continue
    }
    if(p%12===0) {
      bg.fillStyle='#515d70'
      bg.fillRect(keyboard,bottom-1,w,1)
    }
    bg.fillStyle=white
    bg.fillRect(0,from,keyboard-1,to-from)
    bg.fillStyle='#94a3b8'
    bg.fillRect(0,to-1,keyboard-1,1)
    label(bg,p,g,h)
  }
  for(let p=0;p<128;p++) {
    const {sharp,top,bottom}=pianoKey(p,g)
    if(!sharp || top>=h || bottom<=ruler) continue
    bg.fillStyle='#070c14'
    bg.fillRect(0,top,blackWidth,bottom-top)
    bg.fillStyle=ebony
    bg.fillRect(0,top,blackWidth-2,Math.max(1,bottom-top-1))
    bg.fillStyle='#ffffff35'
    bg.fillRect(0,top,blackWidth-3,1)
  }
  bg.fillStyle='#181b21'
  bg.fillRect(0,0,w,ruler)
  backgrounds.set(ctx,{key,image})
  return image
}

export function render(ctx:Context,data:RollData,v:RollView,{ms,left,held,audition}:RollFrame) {
  const {width:w,height:h,dpr,hidden,transpose}=v
  if(w<=keyboard || h<=ruler) return
  const g=geometry(data,v)
  const {span,scale,row,y}=g
  const right=left+span
  const x=(t:number)=>keyboard+(t-left)*scale
  const canvas=ctx.canvas
  if(canvas.width!==Math.round(w*dpr)) canvas.width=Math.round(w*dpr)
  if(canvas.height!==Math.round(h*dpr)) canvas.height=Math.round(h*dpr)
  ctx.resetTransform()
  ctx.drawImage(background(ctx,data,v),0,0)
  ctx.setTransform(dpr,0,0,dpr,0,0)
  ctx.font='11px sans-serif'
  ctx.textBaseline='middle'
  ctx.fillStyle='#363b45'
  for(let i=upper(data.beats,left,at);i<data.beats.length && data.beats[i].ms<right;i++)
    ctx.fillRect(Math.round(x(data.beats[i].ms)),ruler,1,h)
  const active:number[]=[]
  const batches=new Map<string,number[]>()
  const rect=(color:string,a:number,b:number,width:number,height:number)=>{
    let batch=batches.get(color)
    if(!batch) batches.set(color,batch=[])
    batch.push(a,b,width,height)
  }
  for(const lane of data.rows) {
    const p=lane.pitch+(lane.drum?0:transpose)
    const top=Math.round(y(p)), start=Math.max(top,ruler)
    const height=Math.max(1,Math.round(y(p)+row)-start-1)
    if(top>=h || top+row<=ruler) continue
    visible(lane,left,right,n=>{
      if(hidden.includes(n.channel)) return
      const a=Math.max(keyboard,Math.round(x(n.start_ms)))
      const length=Math.max(2,Math.round(x(n.end_ms))-a-1)
      if(n.start_ms<=ms && ms<n.end_ms) {
        highlight(ctx,p,g,h,n.color)
        active.push(a,start,length,height)
      } else rect(n.color,a,start,length,height)
    })
  }
  if(audition!==undefined) highlight(ctx,audition,g,h,'#59efce')
  ctx.font='11px sans-serif'
  for(const [color,batch] of batches) {
    ctx.fillStyle=color
    for(let i=0;i<batch.length;i+=4) ctx.fillRect(batch[i],batch[i+1],batch[i+2],batch[i+3])
  }
  let nextLabel=keyboard
  for(let i=Math.max(0,upper(data.bars,left,at)-1);i<data.bars.length && data.bars[i].ms<right;i++) {
    const bar=data.bars[i], pos=Math.round(x(bar.ms))
    ctx.fillStyle='#ffffff38'
    if(pos>=keyboard) ctx.fillRect(pos,0,1,h)
    if(Math.max(keyboard,pos)<nextLabel) continue
    ctx.fillStyle='#c7cdd7'
    ctx.fillText(bar.number,Math.max(pos,keyboard)+6,11)
    nextLabel=Math.max(pos,keyboard)+40
  }
  ctx.fillStyle='#7efce0'
  ctx.strokeStyle='#c0fff2'
  ctx.lineWidth=1
  for(let i=0;i<active.length;i+=4) {
    const x=active[i],top=active[i+1],width=active[i+2],height=active[i+3]
    ctx.fillRect(x,top,width,height)
    if(!v.reduced && height>=9 && width>2) ctx.strokeRect(x+.5,top+.5,width-1,height-1)
  }
  if(ms<left || ms>right) return
  const pos=Math.round(clamp(x(ms),keyboard,w-2)*dpr)/dpr
  ctx.fillStyle='#91ffe0'
  ctx.fillRect(pos,0,Math.round(2*dpr)/dpr,h)
  ctx.beginPath()
  const radius=held?8:5
  if(held) ctx.fillStyle='#effffb'
  ctx.moveTo(pos+1-radius,0); ctx.lineTo(pos+1+radius,0); ctx.lineTo(pos+1,held?12:7); ctx.fill()
}

// Audio advances in blocks. Predict one display frame, then correct the phase
// against the absolute audio sample so the scroll cannot accumulate drift.
export class RollScroll {
  private at=0
  private position=0
  private rate=0
  sample(ms:number, now:number, speed:number, reset?:boolean) {
    const dt=now-this.at
    const predicted=this.position+dt*speed
    const error=ms-predicted
    // The transport identifies intentional jumps. Standalone callers can
    // still infer a seek from an abrupt change of phase.
    const jump=reset ?? (dt>=100 || Math.abs(error)>=100*speed)
    if(!speed || !this.rate || jump || (reset===undefined && speed!==this.rate)) {
      this.position=ms
    } else if(dt>0) {
      const limit=dt*speed*.18
      const correction=clamp(error*(1-Math.exp(-dt/100)),-limit,limit)
      this.position=Math.max(this.position,predicted+correction)
    }
    this.at=now
    this.rate=speed
    return this.position
  }
}
