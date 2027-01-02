import {loadMix,saveMix} from '../preferences'
import { createProcessing, type AudioSettings } from '../audio/processing'
import type { Sequencer, WorkletSynthesizer } from 'spessasynth_lib'
import processor from 'spessasynth_lib/dist/spessasynth_processor.min.js?url'
import { clamp, upper, type Score, type Beat } from './score'
import { localFont, type SoundFontProvider } from './SoundFontProvider'

export interface Mix extends AudioSettings {
  muted: Set<number>
  solo: Set<number>
  transpose: number
  speed: number
  resumeVolume:number
  subdivision:boolean
  metronome: boolean
  count: number
  loop: boolean
  a: number
  b: number
}

export class SpessaEngine {
  private ctx?: AudioContext
  private synth?: WorkletSynthesizer
  private output?: GainNode
  private dsp?:ReturnType<typeof createProcessing>
  private anchor?:{time:number;ms:number}
  transportRevision=0
  private startFloor?:number
  private startClock() {
    this.visualTime=undefined
    this.transportRevision++
    this.startFloor=this.position
    this.anchor={time:this.ctx!.currentTime,ms:this.position}
  }
  private meter?: AnalyserNode
  private samples = new Float32Array(512)
  level() {
    if (!this.meter) return 0
    this.meter.getFloatTimeDomainData(this.samples)
    let peak = 0
    for (const value of this.samples) peak = Math.max(peak, Math.abs(value))
    return peak
  }
  private seq?: Sequencer
  private core?: typeof import('./audioRuntime')
  private loading?: Promise<void>
  private disposed = false
  private playRequest = 0
  private position = 0
  private countUntil = 0
  private clickIndex = 0
  private clicks = new Set<OscillatorNode>()
  private timer?: number
  private last = -Infinity
  private loadingSong = false
  playing = false
  mix: Mix
  private auditionTimers=new Set<number>()
  private auditionChannel?:number
  private auditionRequest=0
  constructor(public score: Score, private notify: () => void, private font: SoundFontProvider = localFont, unlocked?:AudioContext) {
    this.ctx=unlocked
    this.mix = {muted:new Set(),solo:new Set(),...loadMix(score.id,score.timing.bars.length-1)}
  }
  get counting() { return !!this.countUntil }
  get start() { return this.mix.loop ? this.score.timing.bars[this.mix.a].ms : 0 }

  // The upload dialog can also supply a context resumed by the conversion click.
  private async ready() {
    const ctx = this.ctx ??= new AudioContext({latencyHint:'interactive'})
    const resume = ctx.resume()
    this.loading ??= this.initialize(ctx).catch(error => {
      this.synth?.destroy()
      this.loading = undefined
      this.seq = undefined
      throw error
    })
    await Promise.all([resume, this.loading])
    return ctx
  }
  async playFromGesture() {
    this.stopPreview()
    const request = ++this.playRequest
    const ctx=await this.ready()
    if (this.disposed || request!==this.playRequest) return
    if (this.position >= this.score.timing.duration) this.position = this.start
    if(ctx.state!=="running") throw new Error("AudioContext chưa chạy")
    this.playing = true
    const {count, speed, a, loop} = this.mix
    if (count && this.position === this.start) {
      const bar = this.score.timing.bars[loop ? a : 0]
      const n = count * bar.count
      const step = bar.stepMs / (1000 * speed)
      const first = ctx.currentTime + .025
      this.countUntil = first + n * step
      for (let i = 0; i < n; i++) this.click(first + step * i, i % bar.count === 0)
      this.timer = window.setTimeout(() => this.begin(), (this.countUntil - ctx.currentTime) * 1000)
    } else this.begin()
    this.notify()
  }
  private async initialize(ctx: AudioContext) {
    const [bank, core] = await Promise.all([
      this.font.load(this.score.tracks.map(t => t.program)), import('./audioRuntime'),
      ctx.audioWorklet.addModule(processor)])
    const {WorkletSynthesizer,Sequencer} = core
    this.core = core
    if (this.disposed) return
    const synth = this.synth = new WorkletSynthesizer(ctx)
    this.dsp=createProcessing(ctx,this.mix)
    this.output=this.dsp.input
    synth.connect(this.output)
    this.meter = ctx.createAnalyser()
    this.meter.fftSize = this.samples.length
    this.dsp.output.connect(this.meter).connect(ctx.destination)
    await Promise.all([synth.isReady, synth.soundBankManager.addSoundBank(bank.slice(0), 'local')])
    if (this.disposed) return
    const seq = this.seq = new Sequencer(synth, {skipToFirstNoteOn:false})
    seq.autoNextSong = false
    seq.eventHandler.addEvent('songEnded','transport', () => {
      this.playing = false
      this.position = this.score.timing.duration
      this.cancelClicks()
      this.notify()
    })
    await this.loadSong()
  }
  stopPreview() {
    this.auditionRequest++
    this.auditionTimers.forEach(id=>clearTimeout(id))
    this.auditionTimers.clear()
    if(this.auditionChannel!==undefined) this.synth?.controllerChange(this.auditionChannel,120,0)
  }

  // Keep auditions off the sequencer channels and out of the offline render.
  async preview(pitch:number | {ms:number;endMs:number} | {pitch:number;start_ms:number;end_ms:number;velocity:number}[], alongside=false) {
    if(this.playing && !alongside) this.pause()
    this.stopPreview()
    const request=this.auditionRequest
    await this.ready()
    if(this.disposed || request!==this.auditionRequest) return
    const synth=this.synth!
    if(this.auditionChannel===undefined) {
      const used=new Set(this.score.tracks.map(t=>t.channel))
      let channel=0
      while(channel%16===9 || used.has(channel)) channel++
      for(let n=synth.midiChannels.length;n<=channel;n++) synth.addNewChannel()
      this.auditionChannel=channel
    }
    const channel=this.auditionChannel
    synth.programChange(channel,0)
    const schedule=(fn:()=>void,ms:number)=>{
      if(ms<=0) return fn()
      const id=window.setTimeout(()=>{this.auditionTimers.delete(id);fn()},ms)
      this.auditionTimers.add(id)
    }
    if(typeof pitch==='number') {
      synth.noteOn(channel,pitch,90)
      schedule(()=>synth.noteOff(channel,pitch),250)
      return
    }
    const {ms,endMs}=Array.isArray(pitch)?{ms:0,endMs:Infinity}:pitch
    for(const event of Array.isArray(pitch)?pitch:this.score.sync.events) {
      if(event.start_ms>=endMs || event.end_ms<=ms) continue
      schedule(()=>synth.noteOn(channel,event.pitch,event.velocity),(event.start_ms-ms)/this.mix.speed)
      schedule(()=>synth.noteOff(channel,event.pitch),(Math.min(endMs,event.end_ms)-ms)/this.mix.speed)
    }
  }
  async replaceScore(score:Score) {
    if(this.loading) await this.loading
    if(this.disposed) return
    this.position=clamp(this.read().ms,0,score.timing.duration)
    this.cancelClicks()
    this.stopPreview()
    this.seq?.pause()
    this.synth?.stopAll()
    this.score=score
    const last=score.timing.bars.length-1
    this.mix.a=Math.min(this.mix.a,last)
    this.mix.b=Math.min(this.mix.b,last)
    if(this.seq) {
      await this.loadSong()
    }
    this.notify()
  }
  private loadSong() {
    const seq = this.seq!
    const {BasicMIDI,MIDIMessage} = this.core!
    const {loop, a, b} = this.mix
    const {bars, end} = this.score.meta
    const midi = BasicMIDI.fromArrayBuffer(this.score.midi.slice(0))
    // A hard loop in the audio thread invokes setTimeTicks -> sendMIDIReset ->
    // sendMIDIAllOff (stopAll) and native CC/program/tempo chasing even in a hidden tab.
    if (loop) {
      const boundary = bars[b+1]?.tick ?? end
      // A tie or empty bar may have no wire event at B. Give the native
      // sequencer an exact boundary on the in-memory conductor track.
      midi.tracks[0].addEvents(0, new MIDIMessage(boundary, 0x06, new Uint8Array()))
      midi.flush(true)
      midi.loop = {start:bars[a].tick, end:boundary, type:'hard'}
    }
    this.loadingSong = true
    return new Promise<void>((resolve, reject) => {
      seq.eventHandler.addEvent('midiError', 'load', error => {
        this.loadingSong = false
        reject(error)
      })
      seq.eventHandler.addEvent('songChange', 'load', () => {
        this.loadingSong = false
        seq.loopCount = loop ? Infinity : 0
        this.applyMix()
        seq.currentTime = this.position / 1000
        if (this.playing && !this.counting) { this.startClock(); seq.play() }
        resolve()
      })
      seq.loadNewSongList([midi])
    })
  }
  private begin() {
    if (!this.playing || this.disposed) return
    this.countUntil = 0
    this.last = -Infinity
    this.seq!.currentTime = this.position / 1000
    this.startClock()
    this.seq!.play()
    this.notify()
  }
  private click(at: number, accent: boolean, sub=false) {
    const ctx = this.ctx!
    const oscillator = ctx.createOscillator()
    const gain = ctx.createGain()
    oscillator.frequency.value = accent ? 1540 : sub ? 680 : 980
    gain.gain.setValueAtTime(accent ? .22 : sub ? .065 : .13, at)
    gain.gain.exponentialRampToValueAtTime(.0001, at + .047)
    oscillator.connect(gain).connect(this.output!)
    this.clicks.add(oscillator)
    oscillator.onended = () => { this.clicks.delete(oscillator); gain.disconnect() }
    oscillator.start(at)
    oscillator.stop(at + .05)
  }
  private cancelClicks() {
    window.clearTimeout(this.timer)
    this.countUntil = 0
    this.last = -Infinity
    this.clicks.forEach(o => o.stop())
    this.clicks.clear()
  }
  private schedule(ms: number, beats: Beat[], ctx: AudioContext) {
    // Worklet timeChange acknowledgements can arrive after the first click.
    // Explicit seeks already reset last. Only a wrap or a long stall needs a new index.
    if (ms < this.last-35*this.mix.speed || ms - this.last > 250*this.mix.speed)
      this.clickIndex = upper(beats, ms - 35*this.mix.speed, b => b.ms)
    this.last = ms
    const limit = this.mix.loop ? this.score.timing.bars[this.mix.b].endMs : Infinity
    while (this.clickIndex < beats.length) {
      const b = beats[this.clickIndex]
      if (b.ms >= limit || b.ms > ms + 100 * this.mix.speed) break
      this.click(ctx.currentTime + Math.max(0, b.ms - ms) / (1000 * this.mix.speed), b.accent,b.subdivision)
      this.clickIndex++
    }
  }
  read = () => {
    const ctx = this.ctx
    let ms = this.position
    if (ctx && this.playing && !this.loadingSong) {
      if (this.counting) ms = Math.min(0,(ctx.currentTime - this.countUntil) * 1000 * this.mix.speed)
      else {
        ms = this.seq!.currentTime * 1000
        // A seek posts to the worklet. Its previous position is still readable
        // until the first matching audio block comes back.
        if(this.anchor) {
          const elapsed=(ctx.currentTime-this.anchor.time)*1000
          const expected=this.anchor.ms+elapsed*this.mix.speed
          if(elapsed>0 && Math.abs(ms-expected)<20*this.mix.speed) this.anchor=undefined
          else if(elapsed<250) ms=expected
          else this.anchor=undefined
        }
        if (this.mix.metronome) this.schedule(ms, this.mix.subdivision ?
          this.score.timing.subdivided : this.score.timing.beats, ctx)
      }
    }
    const floor=this.playing && !this.counting ? this.startFloor : undefined
    if(floor!==undefined && ms-floor>750*this.mix.speed) this.startFloor=undefined
    return {ctx, ms, playing:this.playing, floor, speed:this.mix.speed}
  }
  // The roll owns the smoothed frame while mounted. Other views use the compensated clock.
  visualTime?:number
  clockTime?:()=>number
  pause() {
    this.playRequest++
    const freeze=this.playing && !this.counting
    if (freeze) this.position = clamp(this.visualTime ?? this.clockTime?.() ?? this.read().ms,0,this.score.timing.duration)
    this.anchor=undefined
    this.playing = false
    this.seq?.pause()
    if(freeze && this.seq) this.seq.currentTime=this.position/1000
    this.synth?.stopAll()
    this.cancelClicks()
    this.notify()
  }
  resumeHold() {
    if(this.disposed || this.playing || !this.seq || this.position>=this.score.timing.duration) return
    this.playing=true
    this.begin()
  }
  stop() { this.pause(); this.seek(this.start) }
  seek(ms: number) {
    const wasCounting = this.counting
    this.cancelClicks()
    this.position = clamp(ms, 0, this.score.timing.duration)
    if (this.seq) {
      this.synth!.stopAll()
      this.seq.currentTime = this.position / 1000
      if(this.playing) this.startClock()
      if (wasCounting && this.playing) this.seq.play()
    }
    this.notify()
  }
  configure(changes: Partial<Mix>) {
    const old = this.mix
    this.mix = {...old,...changes}
    this.mix.speed = !this.counting && Number.isFinite(this.mix.speed) ? clamp(this.mix.speed,.25,4) : old.speed
    if(old.speed!==this.mix.speed) {
      this.transportRevision++
      if(this.anchor && this.ctx) {
        const now=this.ctx.currentTime
        this.anchor={time:now,ms:this.anchor.ms+(now-this.anchor.time)*1000*old.speed}
      }
    }
    this.mix.volume = clamp(this.mix.volume,0,4)
    if(this.mix.volume) this.mix.resumeVolume=this.mix.volume
    this.mix.transpose = clamp(Math.round(this.mix.transpose),-12,12)
    saveMix(this.score.id,this.mix)
    if (old.loop !== this.mix.loop || (this.mix.loop && (old.a !== this.mix.a || old.b !== this.mix.b))) {
      if (this.counting) this.pause()
      this.position = this.mix.loop ? this.start : this.read().ms
      this.cancelClicks()
      if (this.seq) {
        this.seq.pause()
        this.synth!.stopAll()
        void this.loadSong()
      }
    } else {
      if (!this.counting && (old.speed !== this.mix.speed || old.metronome !== this.mix.metronome || old.subdivision!==this.mix.subdivision)) this.cancelClicks()
      this.applyMix()
    }
    this.notify()
  }
  private applyMix() {
    if (!this.synth || !this.seq) return
    const {muted,solo,transpose,speed} = this.mix
    this.dsp!.update(this.mix)
    if (this.seq.playbackRate !== speed) this.seq.playbackRate = speed
    for (const {channel} of this.score.tracks) {
      const ch = this.synth.midiChannels[channel]
      if (!ch) continue
      const mute = muted.has(channel) || (solo.size > 0 && !solo.has(channel))
      if (ch.systemParameters.isMuted !== mute) ch.setSystemParameter('isMuted', mute)
      if (channel % 16 !== 9 && ch.systemParameters.keyShift !== transpose) ch.setSystemParameter('keyShift', transpose)
    }
  }
  async wav() {
    const {BasicMIDI,WorkletSynthesizer,audioBufferToWav} = await import('./audioRuntime')
    const bank = await this.font.load(this.score.tracks.map(t => t.program))
    const midiSequence = BasicMIDI.fromArrayBuffer(this.score.midi.slice(0))
    const sampleRate = 44100
    const frames = Math.ceil((midiSequence.duration + 2) * sampleRate)
    const ctx = new OfflineAudioContext(2, frames, sampleRate)
    await ctx.audioWorklet.addModule(processor)
    const synth = new WorkletSynthesizer(ctx)
    synth.connect(ctx.destination)
    try {
      await synth.startOfflineRender({midiSequence, loopCount:0, soundBankList:[
        {bankOffset:0, soundBankBuffer:bank.slice(0)}
      ], sequencerOptions:{skipToFirstNoteOn:false}})
      return audioBufferToWav(await ctx.startRendering())
    } finally { synth.destroy() }
  }
  destroy() {
    this.stopPreview()
    this.disposed = true
    this.playing = false
    this.cancelClicks()
    this.synth?.destroy()
    void this.ctx?.close()
  }
}
