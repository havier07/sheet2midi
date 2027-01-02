const rates=[60,75,90,120,144,165,180,240,360]
export class FrameBudget {
  hz=60
  level=0
  private last=0
  private intervals:number[]=[]
  private elapsed=0
  private lost=0
  private frames=0
  private cost=0
  private draws=0
  private pressure=0
  private stable=0
  private parity=false
  get stride() {return this.level===3?2:1}
  get target() {return this.hz/this.stride}
  dpr(native:number) {return this.level>=2?1:native}
  idle() {
    this.last=this.stable=this.pressure=0
    this.parity=false
    this.clear()
  }
  private clear() {
    this.intervals=[]
    this.elapsed=this.lost=this.frames=this.cost=this.draws=0
  }
  drawn(ms:number) {
    this.cost+=ms
    this.draws++
  }
  frame(now:number,omr=false,blocked=false) {
    const dt=now-this.last
    if(this.last && dt>0) {
      this.frames++
      this.elapsed+=dt
      if(dt>2 && dt<25) this.intervals.push(dt)
      this.lost+=Math.max(0,Math.round(dt*this.hz/1000)-1)
      if(blocked) this.lost++
      if(this.elapsed>=500) this.evaluate(omr)
    }
    this.last=now
    this.parity=!this.parity
    return this.stride===1 || this.parity
  }
  private evaluate(omr:boolean) {
    // Use fast intervals, so missed frames don't look like a slower panel.
    const sorted=this.intervals.sort((a,b)=>a-b)
    if(sorted.length>=8) {
      const sample=1000/sorted[Math.floor(sorted.length*.2)]
      const nearest=rates.reduce((a,b)=>Math.abs(b-sample)<Math.abs(a-sample)?b:a)
      if(Math.abs(nearest-sample)<nearest*.06 && (nearest>=this.hz || this.lost<this.frames))
        this.hz=nearest
    }
    const load=this.cost/Math.max(1,this.draws)*this.target/1000
    const drop=this.lost/(this.lost+this.frames)
    const heavy=this.level>=2 ? load>=.9 || drop>=.2 :
      load>=(omr ? .65 : .75) || drop>=(omr ? .07 : .1)
    this.pressure=heavy?this.pressure+this.elapsed:0
    // Recovery must fit the native frame budget even at half-rate.
    this.stable=load*this.stride<.5 && drop<.02 && this.draws?this.stable+this.elapsed:0
    if(this.level<3 && this.pressure>=(this.level?1500:500)) {
      this.level++
      this.pressure=0
    } else if(this.level && this.stable>=4000) {
      this.level--
      this.stable=0
    }
    this.clear()
  }
}
