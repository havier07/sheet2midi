import {useEffect,useState} from 'react'
import type {Mix} from './player/SpessaEngine'
import {clamp} from './player/score'

function read(key:string) {
  try { return JSON.parse(localStorage.getItem('sheet2midi.'+key)??'null') }
  catch { return null }
}
function save(key:string,value:unknown) {
  try {localStorage.setItem('sheet2midi.'+key,JSON.stringify(value))}
  catch { /* Storage can be blocked or full. */ }
}
function bounded(value:unknown,fallback:number,min:number,max:number) {
  return typeof value==='number' && Number.isFinite(value)?clamp(value,min,max):fallback
}

export function useDimension(key:'zoom'|'split'|'height',fallback:number,min:number,max:number) {
  const [value,set]=useState(()=>bounded(read(key),clamp(fallback,min,max),min,max))
  useEffect(()=>save(key,value),[key,value])
  return [value,set] as const
}

export function useRoll(studio:boolean) {
  const [open,set]=useState(()=>studio && read('roll')!==false)
  useEffect(()=>{if(studio) save('roll',open)},[studio,open])
  return [open,set] as const
}

export function loadMix(id:string,last:number) {
  const audio=read('audio')??{}, song=read('song.'+id)??{}
  const preset=audio.preset
  const volume=bounded(audio.volume,1.8,0,4)
  const a=Math.round(bounded(song.a,0,0,last))
  const b=Math.round(bounded(song.b,last,a,last))
  return {
    volume:audio.silent===true?0:volume,
    resumeVolume:volume||1.8,
    speed:Math.round(bounded(audio.speed,1,.25,4)*100)/100,
    preset:['standard','bass','clarity','hall'].includes(preset)?preset:'standard',
    reverb:Math.round(bounded(audio.reverb,0,0,2)) as 0|1|2,
    metronome:audio.metronome===true,subdivision:audio.subdivision===true,
    bassBoost:audio.bassBoost===true,count:Math.round(bounded(audio.count,0,0,2)),
    transpose:Math.round(bounded(song.transpose,0,-12,12)),
    loop:song.loop===true && a===song.a && b===song.b,a,b
  }
}

export function saveMix(id:string,mix:Mix) {
  const {volume,resumeVolume,speed,preset,reverb,metronome,subdivision,bassBoost,count,a,b,loop,transpose}=mix
  save('audio',{volume:volume||resumeVolume,silent:!volume,speed,preset,reverb,metronome,subdivision,bassBoost,count})
  save('song.'+id,{a,b,loop,transpose})
}
