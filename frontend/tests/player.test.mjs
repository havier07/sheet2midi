import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { AudioClockMaster, compensated } from '../src/player/AudioClockMaster.ts'
import { timing } from '../src/player/score.ts'
import { geometry, jumps, lane, rollData, visible } from '../src/player/pianoRoll.ts'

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
