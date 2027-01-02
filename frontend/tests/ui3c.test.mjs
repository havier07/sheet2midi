import assert from 'node:assert/strict'
import test from 'node:test'
import {FrameBudget} from '../src/player/frameBudget.ts'
import {AudioClockMaster} from '../src/player/AudioClockMaster.ts'
import {geometry,pianoKey,pianoPitch,blackWidth} from '../src/player/pianoRoll.ts'
import {speedStep,fromSlider,toSlider} from '../src/player/speed.ts'
import {timing,rememberSpeed,historySeconds} from '../src/utils/jobTiming.ts'

test('clock sleeps until a transport event and draws the final paused frame',t=>{
  const queue=new Map()
  let n=0,playing=false,ms=0
  for(const [key,value] of Object.entries({
    document:new EventTarget(),requestAnimationFrame:fn=>{queue.set(++n,fn);return n},
    cancelAnimationFrame:id=>queue.delete(id)
  })) {
    const old=Object.getOwnPropertyDescriptor(globalThis,key)
    t.after(()=>old?Object.defineProperty(globalThis,key,old):delete globalThis[key])
    Object.defineProperty(globalThis,key,{value,configurable:true})
  }
  const clock=new AudioClockMaster({events:[],notes:[],lyrics:[]},[])
  const seen=[]
  const stop=clock.run(()=>({ms,playing}),x=>seen.push(x))
  function frame() {
    const cb=queue.get(n)
    queue.delete(n)
    cb(performance.now())
  }
  assert.equal(queue.size,0)
  ms=500
  clock.wake()
  clock.wake()
  frame()
  assert.equal(queue.size,0)
  playing=true
  clock.wake()
  frame()
  assert.equal(queue.size,1)
  playing=false
  ms=516
  frame()
  assert.equal(queue.size,0)
  assert.deepEqual(seen,[0,500,500,516])
  stop()
})

test('native refresh, OMR pressure, sustained drops, half-rate and gradual recovery',()=>{
  for(const hz of [60,75,90,120,144,165]) {
    const g=new FrameBudget()
    for(let i=1;i<=hz;i++) {assert.ok(g.frame(i*1000/hz));g.drawn(1)}
    assert.equal(g.target,hz)
  }
  const g=new FrameBudget()
  let now=1
  g.frame(now)
  const run=(count,cost=16,omr=false,dt=1000/60)=>{
    let draws=0
    for(let i=0;i<count;i++) if(g.frame(now+=dt,omr)) {draws++;g.drawn(cost)}
    return draws
  }
  run(65,11.8)
  assert.equal(g.level,0)
  run(65,11.8,true)
  assert.equal(g.level,1)
  run(44)
  assert.equal(g.level,1)
  run(56)
  assert.equal(g.level,2)
  assert.equal(g.dpr(2),1)
  run(115)
  assert.equal(g.level,3)
  assert.equal(run(60,2),30)
  run(165,2)
  assert.equal(g.level,3)
  run(75,2)
  assert.equal(g.level,2)
  run(270,2)
  assert.equal(g.level,1)
  run(270,2)
  assert.equal(g.level,0)
  run(40,1,false,1000/30)
  assert.ok(g.level>0)
})

test('late page 1/3 always includes both future pages, EMA updates with and without SSE',()=>{
  const row=(status,elapsed_seconds=0)=>({stage:'omr_recognition',status,elapsed_seconds,estimated_seconds:20})
  const event={status:'running',progress:20,created_at:new Date(0).toISOString(),eta_seconds:0,
    stage_estimates:[row('running',28),row('pending'),row('pending')]}
  const a=timing(event,0)
  assert.ok(!a.finishing && a.left>40*a.scaleRatio && a.scaleRatio>1)
  const b=timing(event,5000,a.scaleRatio)
  assert.ok(b.scaleRatio>a.scaleRatio)
  assert.equal(timing(event,6000,b.scaleRatio,false).scaleRatio,b.scaleRatio)
  assert.equal(timing(event,500000,b.scaleRatio).scaleRatio<=3.5,true)
  event.progress=98
  assert.equal(timing(event,0).finishing,false)
  event.stage_estimates=[row('completed',6),row('running',1)]
  assert.ok(timing(event,0).scaleRatio<1)
  event.stage_estimates=[row('running',55)]
  assert.ok(timing(event,0).finishing)
  event.progress=94
  assert.equal(timing(event,0).finishing,false)
})

test('only completed OMR jobs calibrate seconds per page, separately for PDF and images',t=>{
  const data=new Map()
  const old=Object.getOwnPropertyDescriptor(globalThis,'localStorage')
  Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{
    getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v)}})
  t.after(()=>old?Object.defineProperty(globalThis,'localStorage',old):delete globalThis.localStorage)
  const event={status:'failed',elapsed_seconds:90,stage_estimates:Array(3).fill({stage:'omr_recognition',status:'completed'})}
  rememberSpeed(event,'pdf')
  assert.equal(historySeconds('pdf'),undefined)
  rememberSpeed({...event,status:'completed'},'pdf')
  assert.equal(historySeconds('pdf'),30)
  assert.equal(historySeconds('image'),undefined)
})

test('white keys meet at black centers, hit testing distinguishes the exposed shoulders',()=>{
  const data={duration:5000,bars:[],low:48,high:72}
  const v={width:960,height:311,pan:0,zoomX:1,zoomY:1}
  const g=geometry(data,v)
  for(const pitch of [61,63,66,68,70]) {
    const center=Math.round(g.y(pitch)+g.row/2)
    assert.equal(pianoKey(pitch-1,g).from,center)
    assert.equal(pianoKey(pitch+1,g).to,center)
    assert.equal(pianoPitch(blackWidth-1,center,data,v),pitch)
    assert.equal(pianoPitch(blackWidth,center,data,v),pitch-1)
    assert.equal(pianoPitch(46,center-1,data,v),pitch+1)
  }
  assert.equal(pianoPitch(12,20,data,v),undefined)
  assert.equal(pianoKey(59,g).from,pianoKey(60,g).to)
})

test('log scale, two magnetic widths, Shift and directional grids',()=>{
  assert.deepEqual([.25,.5,1,2,4].map(toSlider),[0,500,1000,1500,2000])
  for(let x=970;x<=1030;x++) assert.equal(fromSlider(x),1)
  for(const speed of [.96,1.04]) {
    assert.equal(fromSlider(toSlider(speed)),1)
    assert.equal(fromSlider(toSlider(speed),true),speed)
  }
  for(const n of [.5,.75,1.25,1.5,1.75,2,2.5,3,3.5]) {
    assert.equal(fromSlider(toSlider(n)+16),n)
    assert.equal(fromSlider(toSlider(n)-16),n)
  }
  assert.equal(fromSlider(toSlider(2.12)),2.1)
  assert.equal(fromSlider(toSlider(2.12),true),2.12)
  for(const [n,down,up] of [[.25,.25,.3],[1.03,1,1.1],[1.25,1.2,1.3],[2,1.9,2.25],[2.12,2,2.25],[4,3.75,4]]) {
    assert.equal(speedStep(n,-1),down)
    assert.equal(speedStep(n,1),up)
  }
  assert.equal(speedStep(2.1,1,true),2.15)
})
