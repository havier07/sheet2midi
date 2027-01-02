import {clamp} from './score.ts'

const magnets=[1,.5,.75,1.25,1.5,1.75,2,2.5,3,3.5]
export const toSlider=(speed:number)=>Math.round(500*(Math.log2(speed)+2))

export function fromSlider(position:number,fine=false) {
  const x=clamp(position,0,2000)
  if(!fine) {
    for(const n of magnets) if(Math.abs(x-toSlider(n))<=(n===1?30:16)) return n
  }
  const rate=2**(x/500-2)
  const step=fine || rate<=2?100:20
  return Math.round(rate*step)/step
}

export function speedStep(value:number,dir:number,fine=false) {
  const n=Math.round(value*100)
  const step=fine?5:n>200 || (n===200 && dir>0)?25:10
  const next=dir>0?Math.floor(n/step)+1:Math.ceil(n/step)-1
  return clamp(next*step,25,400)/100
}
