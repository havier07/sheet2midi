export type Signature={fifths:number;mode?:string|null}
export type Key={tonic:number;minor:boolean}
type Tone={pitch:number;start_tick:number;end_tick:number;channel_abs:number}
const names=[
  'C Db D Eb E F F# G Ab A Bb B'.split(' '),
  'Cm C#m Dm Ebm Em Fm F#m Gm G#m Am Bbm Bm'.split(' ')
]
const mod=(n:number)=>(n%12+12)%12
export const keyName=(key:Key,offset:number)=>names[+key.minor][mod(key.tonic+offset)]
export function shortest(n:number) {
  const delta=mod(n+6)-6
  return delta===-6 && n>0 ? 6 : delta
}
export const label=(n:number)=>n===0?'Gốc':(n>0?'+':'')+n

// Center and normalize the two Krumhansl–Kessler profiles once.
const profiles=[
  [6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],
  [6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]
].map(row=>{
  const mean=row.reduce((a,b)=>a+b)/12
  const centered=row.map(x=>x-mean)
  const norm=Math.hypot(...centered)
  return centered.map(x=>x/norm)
})

export function detectKey(events:readonly Tone[],signature?:Signature):Key {
  const tones=new Float64Array(12),bass=new Float64Array(12)
  let onset=-1,low=128,ending=-1,last=128
  // Bound work on orchestral files. Keep the cadence intact.
  const tail=Math.max(0,events.length-128)
  // Sample evenly spaced blocks of adjacent voices. A fixed stride can
  // repeatedly pick the same chord member or percussion lane.
  const blocks=Math.min(64,Math.floor(tail/16))
  const sparse=tail>1024
  const count=sparse?blocks*16:tail
  for(let index=0;index<count+events.length-tail;index++) {
    const i=index>=count?tail+index-count:sparse?
      Math.floor((index>>4)*(tail-16)/(blocks-1))+(index&15):index
    const e=events[i]
    if(e.channel_abs%16===9) continue
    const p=e.pitch
    tones[p%12]+=Math.sqrt(Math.max(1,e.end_tick-e.start_tick))*(i<tail?tail/count:1)
    if(e.start_tick!==onset) {
      if(low<128) bass[low%12]++
      onset=e.start_tick
      low=p
    } else low=Math.min(low,p)
    if(e.end_tick>ending || (e.end_tick===ending && p<last)) {
      ending=e.end_tick
      last=p
    }
  }
  if(low<128) bass[low%12]++
  const mean=tones.reduce((a,b)=>a+b)/12
  const norm=Math.hypot(...tones.map(x=>x-mean))||1
  const maxBass=Math.max(1,...bass)
  let best=-Infinity, result={tonic:0,minor:false}
  for(let mode=0;mode<2;mode++) {
    const relative=signature && mod(7*signature.fifths-3*mode)
    for(let k=0;k<12;k++) {
      let dot=0
      for(let j=0;j<12;j++) dot+=tones[(j+k)%12]*profiles[mode][j]
      let score=dot/norm+.16*bass[k]/maxBass+(last<128 && last%12===k ? .24 : 0)
      if(k===relative) score+=.32+(signature?.mode===(mode?'minor':'major') ? .1 : 0)
      if(score>best) {best=score;result={tonic:k,minor:!!mode}}
    }
  }
  return result
}
