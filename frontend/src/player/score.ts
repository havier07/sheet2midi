import { detectKey, type Signature } from './key.ts'
import { apiBase } from '../apiBase.ts'
export interface Interval { start_ms: number; end_ms: number }
export interface Segment extends Interval { musicxml_note_id?: string; mei_xml_id: string; start_tick?: number; measure_seq_idx?: number }
export interface Note extends Interval {
  start_tick: number
  end_tick: number
  measure_seq_idx?: number
  mei_xml_id: string | null
  channel_abs: number
  tied_visual_segments: Segment[]
}
export interface MidiEvent extends Note {
  musicxml_note_id?:string
  velocity:number
  pitch: number
  part_id: string
  port: number
  channel: number
  program: number
  repeat_pass: number
}
export interface Lyric extends Interval {
  mei_syl_id: string
  verse: number
  event_idx: number
  text: string
  line_role: 'primary' | 'romanization' | 'translation'
  furigana?: string
  line_id?: string
  text_warning?: boolean
}
export interface SyncMap {
  version: '2.1'
  score_version: number
  ppqn: number
  tempo_map: {tick: number; us_per_qn: number}[]
  events: MidiEvent[]
  notes: Note[]
  lyrics: Lyric[]
  mei_id_to_page: Record<string, number>
  warnings: string[]
  rhythm_warning?: string[]
  text_warning?: string[]
}
export interface SourceRegion {
  preview:string
  source_bbox:[number, number, number, number]
  approximate?:boolean
}
export interface EditableEvent {
  part_id?:string
  staves?:number
  meter_q?:string|null
  chord_head?:string
  step?:string|null
  alter?:string
  dynamic?:string|null
  articulations?:string[]
  note_id:string
  mei_xml_id:string
  measure:string
  measure_id:string
  staff:string
  voice:string
  pitch:number|null
  rest:boolean
  grace:boolean
  duration_q:string
  rhythm_warning:boolean
  lyrics:{verse:string; text:string; mei_syl_id:string|null; text_warning:boolean; source?:SourceRegion}[]
  source?:SourceRegion
}
export interface Timeline {
  key?:Signature
  editor?:EditableEvent[]
  bars: {tick: number; number: string; pass: number; marks?: string[]}[]
  end: number
  gaps: [number,number][]
  time_signatures: {tick: number; beats: number; unit: number}[]
  stems: string[]
}
export interface Track { channel: number; name: string; color: string; program: number }
export interface Beat { ms: number; accent: boolean; subdivision?:boolean }
export const clamp = (x: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, x))

export function upper<T>(array: readonly T[], time: number, key: (v: T) => number) {
  let lo = 0, hi = array.length
  while (lo < hi) {
    const m = (lo + hi) >>> 1
    if (key(array[m]) <= time) lo = m + 1
    else hi = m
  }
  return lo
}

export function timing(sync: Pick<SyncMap, 'ppqn'|'tempo_map'>, meta: Timeline) {
  const {ppqn, tempo_map} = sync
  // Accumulate integer tick × µs before division, so a jump to a bar line
  // cannot land a fraction of a millisecond before its sync_map attack.
  let elapsed = 0
  const tempos = tempo_map.map(({tick, us_per_qn}, i) => {
    if (i) elapsed += (tick - tempo_map[i-1].tick) * tempo_map[i-1].us_per_qn
    return {tick, elapsed, us_per_qn, ms:elapsed/(1000*ppqn), step: us_per_qn / (1000 * ppqn), bpm: 60000000 / us_per_qn}
  })
  const at = (tick: number) => {
    const t = tempos[Math.max(0, upper(tempos, tick, t => t.tick) - 1)]
    return (t.elapsed + (tick - t.tick) * t.us_per_qn) / (1000 * ppqn)
  }
  const beats: Beat[] = [], subdivided: Beat[] = []
  const bars = meta.bars.map((bar, i) => {
    const end = meta.bars[i+1]?.tick ?? meta.end
    const sig = meta.time_signatures[upper(meta.time_signatures, bar.tick, s => s.tick) - 1]
      ?? {beats: 4, unit: 4}
    const group = sig.unit === 8 && [6,9,12].includes(sig.beats) ? 3 : 1
    const step = ppqn * 4 * group / sig.unit
    const count = sig.beats / group
    let tick = bar.tick
    for (let j = 0; tick < end; j++) {
      beats.push({ms: at(tick), accent: j === 0})
      subdivided.push(beats[beats.length-1])
      const parts=group===3?3:2
      const advance=(offset:number)=>{
        let next=tick+offset
        for (const [start, stop] of meta.gaps) {
          if (tick < start && next >= start) next += stop - start
        }
        return next
      }
      for(let k=1;k<parts;k++) {
        const sub=advance(step*k/parts)
        if(sub<end) subdivided.push({ms:at(sub),accent:false,subdivision:true})
      }
      tick=advance(step)
    }
    return {...bar, ms: at(bar.tick), endMs: at(end), count, stepMs: step * tempos[upper(tempos, bar.tick, t => t.tick)-1].step}
  })
  return {bars, tempos, beats, subdivided, duration: at(meta.end)}
}
export type Timing = ReturnType<typeof timing>
export const palette = ['#008976','#bf4568','#6656ce','#b45c18','#117cc6','#9f489d']

// Older jobs may lack the auxiliary timeline.
function artifactTimeline(sync:SyncMap,doc:Document):Timeline {
  const measures = doc.querySelectorAll('measure')
  const starts = new Map<number,number>()
  let end=0
  for (const n of sync.notes) {
    end=Math.max(end,n.end_tick)
    starts.set(n.start_tick,Math.min(starts.get(n.start_tick) ?? Infinity,n.measure_seq_idx ?? 0))
    for (const s of n.tied_visual_segments) {
      if (s.start_tick!=null && s.measure_seq_idx!=null) starts.set(s.start_tick,s.measure_seq_idx)
    }
  }
  for (const event of sync.events) end=Math.max(end,event.end_tick)
  const bars:Timeline['bars']=[]
  const time_signatures:Timeline['time_signatures']=[]
  const meters:{beats:number;unit:number}[]=[]
  let meter={beats:4,unit:4}
  for (const element of doc.querySelectorAll('scoreDef,measure')) {
    const sig=element.querySelector('meterSig')
    const beats=Number(sig?.getAttribute('count')), unit=Number(sig?.getAttribute('unit'))
    if (Number.isInteger(beats) && beats>0 && [1,2,4,8,16,32,64,128].includes(unit)) meter={beats,unit}
    if (element.localName==='measure') meters.push(meter)
  }
  const visits=new Map<number,number>()
  let previous=-1
  for (const [tick,i] of [...starts].sort(([a],[b])=>a-b)) {
    if (previous===i) continue
    const measure=measures[i]
    if (meters[i] && meters[i]!==meters[previous]) time_signatures.push({tick:bars.length ? tick : 0,...meters[i]})
    const pass=(visits.get(i) ?? 0)+1
    visits.set(i,pass)
    bars.push({tick:bars.length ? tick : 0,number:measure?.getAttribute('n') ?? String(i+1),pass,
      marks:Array.from(measure?.querySelectorAll('reh') ?? [],m=>m.textContent?.trim() ?? '').filter(Boolean)})
    previous=i
  }
  if (!bars.length) bars.push({tick:0,number:'1',pass:1})
  return {bars,end,gaps:[],time_signatures,stems:[]}
}

export const validJob = (id:unknown):id is string=>typeof id==='string' && /^[a-zA-Z0-9_-]{1,128}$/.test(id)
export async function loadScore(id: string, signal: AbortSignal, apiKey='') {
  if (!validJob(id)) throw new Error('Mã bản nhạc không hợp lệ')
  const local = /^(study|long|g0[1-9]|g10)$/.test(id)
  const base = local ? '/sandbox/'+id+'/' : apiBase+'/api/v1/jobs/'+id+'/artifacts/'
  const versions=new Set<string>()
  async function get(name: string) {
    const r = await fetch(base + name, {signal,headers:apiKey&&!local?{'X-API-Key':apiKey}:undefined})
    if (!r.ok) throw new Error('Không tải được ' + name)
    const version=r.headers.get('X-Score-Version')
    if(version) versions.add(version)
    return r
  }
  const [sync, timeline, mei, midi]: [SyncMap,Timeline|null,string,ArrayBuffer] = await Promise.all([
    get('sync_map.json').then(r => r.json()), get('timeline.json').then(r => r.json()).catch(e=>{
      if(local || signal.aborted) throw e
      return null
    }),
    get('output.mei').then(r => r.text()), get('output.mid').then(r => r.arrayBuffer())
  ])
  if(versions.size>1) throw new Error('Bản nhạc vừa thay đổi. Vui lòng tải lại.')
  return prepareScore(id,base,sync,timeline,mei,midi)
}

export function prepareScore(id:string,base:string,sync:SyncMap,timeline:Timeline|null,mei:string,midi:ArrayBuffer) {
  if(timeline?.editor) {
    const rhythm=new Set(sync.rhythm_warning)
    const text=new Set(sync.text_warning)
    for(const event of timeline.editor) {
      if(event.rhythm_warning) rhythm.add(event.measure_id)
      for(const line of event.lyrics) if(line.text_warning && line.mei_syl_id) text.add(line.mei_syl_id)
    }
    sync.rhythm_warning=[...rhythm]
    sync.text_warning=[...text]
  }
  if (sync.version !== '2.1') throw new Error('Cần sync_map phiên bản 2.1')
  const names = new Map<string,string>()
  const doc = new DOMParser().parseFromString(mei, 'application/xml')
  const meta = timeline ?? artifactTimeline(sync,doc)
  doc.querySelectorAll('staffDef').forEach(s => {
    const part = s.querySelector('instrDef')?.getAttribute('xml:id')
    if (part) names.set(part, s.querySelector('label')?.textContent || part)
  })
  const channels = new Map<number, Track>()
  for (const e of sync.events) {
    const channel = e.port * 16 + e.channel
    if (!channels.has(channel)) channels.set(channel, {channel, name: names.get(e.part_id) ?? e.part_id,
      program: e.program, color: palette[channels.size % palette.length]})
  }
  const tracks = [...channels.values()].sort((a,b) => a.channel - b.channel)
  if (!timeline) meta.stems=tracks.map(t=>t.name)
  const sig=doc.querySelector('scoreDef keySig')?.getAttribute('sig')
  const fallback=sig && /^([0-7])[sf]?$/.test(sig)?{fifths:Number(sig[0])*(sig.endsWith('f')?-1:1)}:undefined
  const originalKey=detectKey(sync.events,meta.key??fallback)
  return {id, base, sync, meta, mei, midi, tracks, originalKey, timing: timing(sync, meta)}
}
export type Score = Awaited<ReturnType<typeof loadScore>>
