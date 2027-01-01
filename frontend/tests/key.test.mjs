import { test } from 'node:test'
import assert from 'node:assert/strict'
import { detectKey,keyName,shortest } from '../src/player/key.ts'

function cadence(tonic,minor) {
  return [0,minor?3:4,7,5,minor?8:9,7,11,0].map((p,i)=>({
    pitch:tonic+p,channel_abs:0,start_tick:i*960,end_tick:(i+1)*960
  }))
}

test('Relative keys with and without a written signature, ignoring drums on every port',()=>{
  for(const [name,tonic,minor,fifths] of [['D',62,false,2],['Bm',59,true,2],['F',65,false,-1],['Dm',62,true,-1]]) {
    const notes=cadence(tonic,minor)
    notes.push({pitch:36,start_tick:0,end_tick:1000000,channel_abs:25})
    for(const sig of [undefined,{fifths}]) assert.equal(keyName(detectKey(notes,sig),0),name)
  }
  assert.equal(keyName(detectKey([],{fifths:-1,mode:'minor'}),0),'Dm')
})

test('Octave labels and shortest offsets wrap in both directions',()=>{
  for(const [minor,names] of [[false,'C Db D Eb E F F# G Ab A Bb B'],[true,'Cm C#m Dm Ebm Em Fm F#m Gm G#m Am Bbm Bm']]) {
    const key={tonic:0,minor}
    for(let n=-120;n<=120;n++) {
      assert.equal(keyName(key,n),names.split(' ')[(n+120)%12])
      assert.equal(keyName(key,shortest(n)),keyName(key,n))
      assert.ok(Math.abs(shortest(n))<=6)
    }
  }
})

test('Large MIDI key detector benchmark',()=>{
  const events=Array.from({length:2048},(_,i)=>cadence(62,false).map(n=>({...n,start_tick:n.start_tick+i*7680,end_tick:n.end_tick+i*7680}))).flat()
  for(let i=0;i<20;i++) detectKey(events)
  const start=performance.now()
  for(let i=0;i<500;i++) assert.equal(keyName(detectKey(events),0),'D')
  console.log('16k notes, mean ms:',(performance.now()-start)/500)
})
