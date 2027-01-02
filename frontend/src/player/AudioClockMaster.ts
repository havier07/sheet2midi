import { clamp, upper, type Interval, type Lyric, type SyncMap, type Track } from './score.ts'

interface Mark extends Interval { id: string; color: string; lyric?: Lyric }
type Branch = { split: number; starts: Mark[]; ends: Mark[]; left?: Branch; right?: Branch }
const start = (m: Mark) => m.start_ms
const end = (m: Mark) => m.end_ms

// Centered interval tree for jumps. Each mark lives in exactly one node.
// A point query visits one path and only the K active marks, O(log N + K).
function index(sorted: Mark[]): Branch | undefined {
  if (!sorted.length) return
  const split = sorted[sorted.length >> 1].start_ms
  const left: Mark[] = [], right: Mark[] = [], starts: Mark[] = []
  for (const m of sorted) {
    if (m.end_ms <= split) left.push(m)
    else if (m.start_ms > split) right.push(m)
    else starts.push(m)
  }
  return {split, starts, ends: [...starts].sort((a,b) => end(b)-end(a)),
    left: index(left), right: index(right)}
}

class Cursor {
  readonly starts: Mark[]
  private readonly ends: Mark[]
  private readonly tree?: Branch
  private i = 0
  private j = 0
  constructor(marks: Mark[]) {
    this.starts = marks.filter(m => end(m) > start(m)).sort((a,b) => start(a)-start(b))
    this.ends = [...this.starts].sort((a,b) => end(a)-end(b))
    this.tree = index(this.starts)
  }
  get next() { return this.starts[this.i] }
  seek(t: number, add: (m: Mark) => void) {
    this.i = upper(this.starts, t, start)
    this.j = upper(this.ends, t, end)
    let node = this.tree
    while (node) {
      const before = t < node.split
      for (const m of before ? node.starts : node.ends) {
        if (start(m) > t || end(m) <= t) break
        add(m)
      }
      node = before ? node.left : node.right
    }
  }
  advance(t: number, add: (m: Mark) => void, remove: (m: Mark) => void) {
    while (this.next && start(this.next) <= t) add(this.starts[this.i++])
    while (this.j < this.ends.length && end(this.ends[this.j]) <= t) remove(this.ends[this.j++])
  }
}

export function compensated(ms: number, ctx: Pick<AudioContext,'outputLatency'|'baseLatency'>, offset: number, speed=1) {
  return ms - speed*(clamp(ctx.outputLatency || ctx.baseLatency || 0, 0, .5) * 1000 - clamp(offset,-250,250))
}

export class AudioClockMaster {
  readonly counts = new Map<string, number>()
  readonly colors = new Map<string, string>()
  readonly singing = new Set<Lyric>()
  readonly positions = new Map<string, number[]>()
  readonly notes: Cursor
  private readonly lyrics: Cursor
  timestamp=0
  private previous = -Infinity
  wake = () => {}
  private changed = false
  private offset = 0
  private listeners = new Set<() => void>()
  private frames = new Set<(ms:number) => void>()
  focus?: string
  time = 0
  get offsetMs() { return this.offset }
  set offsetMs(value: number) {
    this.offset = clamp(value, -250, 250)
    try { localStorage.setItem('sheet2midi.offset', String(this.offset)) } catch { /* private mode */ }
    this.previous = -Infinity
  }
  constructor(sync: SyncMap, tracks: Track[]) {
    try { this.offset = clamp(Number(localStorage.getItem('sheet2midi.offset')) || 0, -250, 250) } catch {}
    const colors = new Map(tracks.map(t => [t.channel, t.color]))
    const marks: Mark[] = []
    const seen = new Set<string>()
    // Notes can contain extra visual unisons sharing a physical MIDI event.
    for (const event of [...sync.events, ...sync.notes]) {
      const segments = event.tied_visual_segments.length ? event.tied_visual_segments : [event]
      for (const s of segments) {
        const id = s.mei_xml_id
        if (!id) continue
        const key = [id, s.start_ms, s.end_ms, event.channel_abs].join('/')
        if (seen.has(key) && !('part_id' in event)) continue
        seen.add(key)
        marks.push({id, start_ms:s.start_ms, end_ms:s.end_ms, color:colors.get(event.channel_abs) ?? '#008976'})
      }
    }
    this.notes = new Cursor(marks)
    for (const m of this.notes.starts) {
      const times = this.positions.get(m.id) ?? []
      times.push(m.start_ms)
      this.positions.set(m.id, times)
    }
    this.lyrics = new Cursor(sync.lyrics.map(lyric => ({
      ...lyric, lyric, id: lyric.mei_syl_id, color: colors.get(sync.events[lyric.event_idx]?.channel_abs) ?? '#008976'
    })))
  }
  subscribe(fn: () => void) {
    this.listeners.add(fn)
    return () => { this.listeners.delete(fn) }
  }
  onFrame(fn: (ms:number) => void) {
    this.frames.add(fn)
    return () => { this.frames.delete(fn) }
  }
  private add = (m: Mark) => {
    this.counts.set(m.id, (this.counts.get(m.id) ?? 0) + 1)
    this.colors.set(m.id, m.color)
    if (m.lyric) this.singing.add(m.lyric)
    else this.focus = m.id
    this.changed = true
  }
  private remove = (m: Mark) => {
    const n = (this.counts.get(m.id) ?? 1) - 1
    if (n) this.counts.set(m.id,n)
    else { this.counts.delete(m.id); this.colors.delete(m.id) }
    if (m.lyric) this.singing.delete(m.lyric)
    this.changed = true
  }
  update(t: number, reset = false, playing=false) {
    this.time = t
    if (reset || t < this.previous || t - this.previous > 250) {
      this.counts.clear()
      this.colors.clear()
      this.singing.clear()
      this.focus = undefined
      this.notes.seek(t, this.add)
      this.lyrics.seek(t, this.add)
      this.changed = true
    } else {
      this.notes.advance(t, this.add, this.remove)
      this.lyrics.advance(t, this.add, this.remove)
    }
    if (playing || reset || t !== this.previous) this.frames.forEach(fn => fn(t))
    this.previous = t
    if (this.changed) {
      this.changed = false
      queueMicrotask(()=>this.listeners.forEach(fn => fn()))
    }
  }
  run(read: () => {ms: number; ctx?: AudioContext; playing: boolean; floor?: number; speed?:number}, paint: (ms: number, now: number) => void) {
    let raf=0
    const tick = (now: number, reset = false) => {
      raf=0
      this.timestamp=now
      const {ms, ctx, playing, floor, speed} = read()
      const t = ctx && playing ? Math.max(floor??-Infinity,compensated(ms, ctx, this.offset,speed)) : ms
      this.update(t, reset, playing)
      paint(t, now)
      if(playing && !document.hidden) this.wake()
    }
    this.wake=()=>{if(!raf) raf=requestAnimationFrame(tick)}
    const visible = () => {
      cancelAnimationFrame(raf)
      raf=0
      if (!document.hidden) tick(performance.now(), true)
    }
    document.addEventListener('visibilitychange', visible)
    tick(performance.now(),true)
    return () => {
      document.removeEventListener('visibilitychange', visible)
      this.wake=()=>{}
      cancelAnimationFrame(raf)
    }
  }
}
