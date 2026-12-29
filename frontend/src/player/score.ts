export interface Interval { start_ms: number; end_ms: number }
export interface Segment extends Interval { mei_xml_id: string }
export interface Note extends Interval {
  mei_xml_id: string | null
  channel_abs: number
  tied_visual_segments: Segment[]
}
export interface MidiEvent extends Note {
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
export interface Timeline {
  bars: {tick: number; number: string; pass: number}[]
  end: number
  gaps: [number,number][]
  time_signatures: {tick: number; beats: number; unit: number}[]
  stems: string[]
}
export interface Track { channel: number; name: string; color: string; program: number }
export interface Beat { ms: number; accent: boolean }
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
  let ms = 0
  const tempos = tempo_map.map(({tick, us_per_qn}, i) => {
    if (i) ms += (tick - tempo_map[i-1].tick) * tempo_map[i-1].us_per_qn / (1000 * ppqn)
    return {tick, ms, step: us_per_qn / (1000 * ppqn), bpm: 60000000 / us_per_qn}
  })
  const at = (tick: number) => {
    const t = tempos[Math.max(0, upper(tempos, tick, t => t.tick) - 1)]
    return t.ms + (tick - t.tick) * t.step
  }
  const beats: Beat[] = []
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
      const previous = tick
      tick += step
      for (const [start, stop] of meta.gaps) {
        if (previous < start && tick >= start) tick += stop - start
      }
    }
    return {...bar, ms: at(bar.tick), endMs: at(end), count, stepMs: step * tempos[upper(tempos, bar.tick, t => t.tick)-1].step}
  })
  return {bars, tempos, beats, duration: at(meta.end)}
}
export type Timing = ReturnType<typeof timing>
export const palette = ['#008976','#bf4568','#6656ce','#b45c18','#117cc6','#9f489d']

export async function loadScore(id: string, signal: AbortSignal) {
  const base = '/sandbox/' + id + '/'
  async function get(name: string) {
    const r = await fetch(base + name, {signal})
    if (!r.ok) throw new Error('Không tải được ' + name)
    return r
  }
  const [sync, meta, mei, midi]: [SyncMap,Timeline,string,ArrayBuffer] = await Promise.all([
    get('sync_map.json').then(r => r.json()), get('timeline.json').then(r => r.json()),
    get('output.mei').then(r => r.text()), get('output.mid').then(r => r.arrayBuffer())
  ])
  if (sync.version !== '2.1') throw new Error('Cần sync_map phiên bản 2.1')
  const names = new Map<string,string>()
  const doc = new DOMParser().parseFromString(mei, 'application/xml')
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
  return {id, base, sync, meta, mei, midi, tracks, timing: timing(sync, meta)}
}
export type Score = Awaited<ReturnType<typeof loadScore>>
