import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { AudioClockMaster, compensated } from '../src/player/AudioClockMaster.ts'
import { timing } from '../src/player/score.ts'
import { geometry, jumps, lane, rollData, visible, RollScroll, render } from '../src/player/pianoRoll.ts'

test('Roll scroll filters audio block jitter and resets on jumps, pause and speed changes',()=>{
  for(const hz of [60,120]) {
    const scroll=new RollScroll()
    const interval=1000/hz
    let last=scroll.sample(0,0,1)
    for(let i=1;i<=hz*10;i++) {
      const t=i*interval
      const x=scroll.sample(t+(i%2?4:-4),t,1)
      assert.ok(Math.abs(x-last-interval)<0.8)
      assert.ok(Math.abs(x-t)<1)
      last=x
    }
    assert.equal(scroll.sample(120,10016,1),120)
    assert.equal(scroll.sample(148,10032,2),148)
    assert.equal(scroll.sample(175,10048,0),175)
  }
})

const read = (id, name='sync_map') => JSON.parse(readFileSync('public/sandbox/'+id+'/'+name+'.json','utf8'))
const makeClock = sync => new AudioClockMaster(sync, [])

test('Viewport retains sustained notes across 12,000 attacks and excludes both outside edges',()=>{
  const notes=Array.from({length:12000},(_,i)=>({start_ms:i,end_ms:i+1}))
  const held={start_ms:0,end_ms:12000}
  const row=lane([held,...notes])
  const actual=[]
  visible(row,11991,11994,n=>actual.push(n))
  assert.deepEqual(actual,[held,...notes.slice(11991,11994)])
})

test('Roll and score use identical time windows, marks, repeat visits and absolute channels',()=>{
  function fixture(id) {
    const sync=read(id)
    return {sync,timing:timing(sync,read(id,'timeline')),tracks:[]}
  }
  const study=fixture('study')
  assert.deepEqual(jumps(study).slice(0,3).map(m=>m.label),['Intro','A','Chorus'])
  assert.equal(jumps(study)[2].ms,study.timing.bars[8].ms)
  const flute=fixture('g04')
  assert.deepEqual(jumps(flute).map(m=>m.ms),flute.sync.events.map(n=>n.start_ms))
  const strings=fixture('g06')
  const data=rollData(strings)
  assert.ok(data.rows.some(l=>l.drum && l.notes[0].channel===9))
  assert.ok(data.rows.some(l=>!l.drum && l.notes[0].channel===16))
  const g=geometry(data,{width:1048,height:200,pan:0,zoomX:2,zoomY:1})
  assert.equal(g.leftAt(0),0)
  assert.equal(g.leftAt(1000),500)
  assert.equal((750-g.leftAt(1000))*g.scale,500)
})

test('Frame listeners advance within a single note, skip idle frames and detach',()=>{
  const clock=makeClock(read('g04'))
  const times=[]
  const off=clock.onFrame(ms=>times.push(ms))
  for (const ms of [0,16,16,32,4]) clock.update(ms)
  off()
  clock.update(50)
  assert.deepEqual(times,[0,16,32,4])
})

test('Latency uses speaker fallback, offset and bounded compensation', () => {
  assert.equal(compensated(500,{outputLatency:0,baseLatency:.03},15),485)
  assert.equal(compensated(1000,{outputLatency:.1},25,4),700)
  assert.equal(compensated(1000,{outputLatency:.1},25,.25),981.25)
  assert.equal(compensated(500,{outputLatency:3},500),250)
  assert.equal(compensated(500,{outputLatency:-1},-450),250)
})

test('Overlapping voices keep one visual note active through a release and a seek', () => {
  const voice = {part_id:'P1', mei_xml_id:'note', start_ms:0, end_ms:800, tied_visual_segments:[]}
  const c = makeClock({events:[voice,{...voice,start_ms:100,end_ms:200}],notes:[],lyrics:[]})
  for (const [ms,count] of [[0,1],[100,2],[200,1],[400,1],[180,2],[799,1],[800,0]]) {
    c.update(ms)
    assert.equal(c.counts.get('note') ?? 0,count)
  }
})

test('g03 tie across endings and native S1C verse selection', () => {
  const sync = read('g03')
  const c = makeClock(sync)
  for (const ms of [0,499,500,1000,1500,800,50]) {
    c.update(ms)
    const pass = Math.floor(ms/1000)
    const note = sync.events[pass].tied_visual_segments[Number(ms % 1000 >= 500)]
    assert.ok(c.counts.has(note.mei_xml_id))
    assert.equal([...c.singing][0].verse, pass+1)
    assert.equal(c.counts.size,2)
  }
})
test('g04 compound beats skip caesura and integrate tempo changes', () => {
  const sync = read('g04')
  const t = timing(sync,read('g04','timeline'))
  assert.equal(t.beats.length,2)
  assert.equal(t.bars[0].count,2)
  assert.ok(t.beats[1].ms > sync.events[1].start_ms)
  assert.ok(Math.abs(t.duration-sync.events.at(-1).end_ms)<1e-6)
})
test('g05 cross-port and g06 percussion channels are distinct', () => {
  const sync = read('g05')
  assert.equal(new Set(sync.events.map(e=>e.channel_abs)).size,18)
  assert.ok(read('g06').events.some(e=>e.channel_abs===9))
})
test('Sequential and indexed clocks match half-open intervals for every fixture', () => {
  for (const id of ['study',...Array.from({length:10},(_,i)=>'g'+String(i+1).padStart(2,'0'))]) {
    const sync = read(id)
    const c = makeClock(sync)
    // The compiler can merge simultaneous unisons into one note-on with two visual IDs.
    const spans = [...sync.events,...sync.notes].flatMap(e=>e.tied_visual_segments.length
      ? e.tied_visual_segments : [{start_ms:e.start_ms,end_ms:e.end_ms,mei_xml_id:e.mei_xml_id}])
    for (const t of [...spans.flatMap(e=>[e.start_ms,e.end_ms]),-100].sort((a,b)=>a-b)) {
      const ids = new Set([...spans,...sync.lyrics].filter(e=>e.start_ms<=t&&t<e.end_ms)
        .map(e=>e.mei_syl_id||e.mei_xml_id).filter(Boolean))
      c.update(t)
      assert.deepEqual(new Set(c.counts.keys()),ids)
      c.update(t,true)
      assert.deepEqual(new Set(c.counts.keys()),ids)
    }
  }
})

test('Smart beat follows real bars, tempo changes, and ternary subdivisions',()=>{
  const t=timing({ppqn:960,tempo_map:[{tick:0,us_per_qn:500000},{tick:960,us_per_qn:1000000}]},
    {bars:[{tick:0},{tick:2880}],time_signatures:[{tick:0,beats:6,unit:8},{tick:2880,beats:2,unit:4}],end:4800,gaps:[]})
  assert.deepEqual(t.beats.map(b=>b.accent),[true,false,true,false])
  assert.deepEqual(t.subdivided.map(b=>b.ms),[0,250,500,1000,1500,2000,2500,3000,3500,4000])
  assert.equal(t.subdivided.filter(b=>b.subdivision).length,6)
})

test('Explicit transport epochs reject stale worklet positions at both refresh rates',()=>{
  for(const hz of [60,120]) {
    const scroll=new RollScroll()
    const dt=1000/hz
    let prior=scroll.sample(21818,7800,1,true)
    for(const [i,offset] of [0,-11,544,-250,15,10,0].entries()) {
      const next=scroll.sample(21818+i*dt+offset,7800+i*dt,1,false)
      assert.ok(next>=prior && next-prior<=1.19*dt)
      prior=next
    }
    assert.equal(scroll.sample(0,8050,1,true),0)
  }
})

test('Playhead edges align to physical pixels and reuse the static layer at Windows DPI scales',t=>{
  const original=globalThis.OffscreenCanvas
  t.after(()=>{if(original) globalThis.OffscreenCanvas=original;else delete globalThis.OffscreenCanvas})
  const calls=[],images=[]
  const ctx={canvas:{},resetTransform(){},setTransform(){},fillText(){},beginPath(){},moveTo(){},lineTo(){},fill(){},
    fillRect(x,y,w,h){if(this.fillStyle==='#91ffe0') calls.push([x,w])},
    drawImage(image){images.push(image)}}
  globalThis.OffscreenCanvas=class {getContext(){return {...ctx}}}
  const data={rows:[],bars:[],beats:[],duration:30000,low:45,high:86}
  for(const dpr of [1,1.25,1.5,2]) {
    const view={dpr,width:1111,height:200,pan:0,zoomX:1,zoomY:1,hidden:[],transpose:0}
    for(const ms of [1789.3,1800.7]) {
      render(ctx,data,view,{ms,left:0})
      const [x,width]=calls.at(-1)
      assert.equal(x*dpr,Math.round((48+ms*1063/12000)*dpr))
      assert.ok(Number.isInteger(width*dpr))
    }
    assert.equal(images.at(-1),images.at(-2))
  }
})

test('Active keys use a single solid fill, with borders only for tall notes',t=>{
  const original=globalThis.OffscreenCanvas
  t.after(()=>{if(original) globalThis.OffscreenCanvas=original;else delete globalThis.OffscreenCanvas})
  const fills=[],borders=[]
  const ctx={canvas:{},resetTransform(){},setTransform(){},fillText(){},beginPath(){},moveTo(){},lineTo(){},fill(){},
    fillRect(x,y,w,h){if(x===48 && y>=21) fills.push([this.fillStyle,h])},
    strokeRect(...args){borders.push(args)},drawImage(){}}
  globalThis.OffscreenCanvas=class {getContext(){return {...ctx,fillRect(){}}}}
  const data={rows:[{pitch:60,...lane([{start_ms:0,end_ms:3000,color:'#008976',channel:0}])}],
    bars:[],beats:[],duration:12000,low:45,high:75}
  const view={dpr:1,width:1200,height:196,pan:0,zoomX:1,zoomY:1,hidden:[],transpose:0}
  render(ctx,data,view,{ms:100,left:0})
  assert.deepEqual(fills,[['#7efce0',4]])
  assert.equal(borders.length,0)
  render(ctx,data,{...view,zoomY:2},{ms:100,left:0})
  assert.deepEqual(fills.at(-1),['#7efce0',9])
  assert.equal(borders.length,1)
})
