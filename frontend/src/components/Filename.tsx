import {minimalMotion} from '../motion'

export function Filename({name}:{name:string}) {
  const text=name.normalize('NFC')
  return <span className="filename" onPointerEnter={e=>{
    const el=e.currentTarget
    if(minimalMotion() || el.scrollWidth<=el.clientWidth) return
    const width=el.querySelector('i')!.getBoundingClientRect().width
    el.style.setProperty('--duration',(width+36)/45+'s')
    el.classList.add('overflow')
  }} onPointerLeave={e=>e.currentTarget.classList.remove('overflow')}>
    <i>{text}</i><b aria-hidden="true" data-copy={text}/></span>
}
