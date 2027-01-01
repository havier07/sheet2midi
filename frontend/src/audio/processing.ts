export type Preset='standard'|'hall'|'bass'|'clarity'
export interface AudioSettings {
  preset:Preset
  bassBoost:boolean
  reverb:0|1|2
  volume:number
}

export function softClip() {
  // Unity through the quiet range, continuous slope at the knee.
  return Float32Array.from({length:8193},(_,i)=>{
    const x=i/4096-1, a=Math.abs(x)
    return Math.sign(x)*(a<=.75?a:.75+.23*Math.tanh((a-.75)/.23))
  })
}

function impulse(ctx:BaseAudioContext) {
  const buffer=ctx.createBuffer(2,Math.round(ctx.sampleRate*2.2),ctx.sampleRate)
  let seed=1234
  for(let ch=0;ch<2;ch++) {
    const samples=buffer.getChannelData(ch)
    for(let i=Math.round(.018*ctx.sampleRate);i<samples.length;i++) {
      seed=(Math.imul(seed,1664525)+1013904223)>>>0
      samples[i]=(seed/2147483648-1)*(1-i/samples.length)**3
    }
  }
  return buffer
}

export function createProcessing(ctx:BaseAudioContext,initial:AudioSettings) {
  function filter(type:BiquadFilterType,hz:number) {
    const node=ctx.createBiquadFilter()
    node.type=type
    node.frequency.value=hz
    return node
  }
  const input=ctx.createGain(), master=ctx.createGain()
  const cut=filter('highpass',32), bass=filter('lowshelf',100), clarity=filter('peaking',2800)
  const wet=ctx.createGain(), room=ctx.createConvolver()
  const limiter=ctx.createDynamicsCompressor(), clip=ctx.createWaveShaper()
  limiter.threshold.value=-3
  limiter.knee.value=3
  limiter.ratio.value=20
  limiter.attack.value=.001
  limiter.release.value=.08
  clip.curve=softClip()
  input.connect(cut).connect(bass).connect(clarity).connect(master)
  master.connect(limiter).connect(clip)
  // The dry path keeps the normal preset inexpensive. Allocate the IR on demand.
  wet.gain.value=0
  master.gain.value=initial.volume
  function update({preset,bassBoost,reverb,volume}:AudioSettings) {
    const boost=preset==='bass'||bassBoost
    const set=(param:AudioParam,value:number)=>param.setTargetAtTime(value,ctx.currentTime,.012)
    set(cut.frequency,boost?32:5)
    set(bass.gain,(preset==='bass'?4:0)+(bassBoost?3:0))
    set(clarity.gain,preset==='clarity'?2.5:0)
    if(reverb && !room.buffer) {
      room.buffer=impulse(ctx)
      clarity.connect(room).connect(wet).connect(master)
    }
    set(wet.gain,[0,.14,.32][reverb])
    set(master.gain,Math.max(0,Math.min(4,volume)))
  }
  update(initial)
  return {input,output:clip,update}
}
