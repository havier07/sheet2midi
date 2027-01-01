export function Filename({name}:{name:string}) {
  return <span className="filename" onPointerEnter={e=>{
    const el=e.currentTarget
    const distance=el.scrollWidth-el.clientWidth
    if(distance>0) {
      el.style.setProperty('--travel',-distance+'px')
      el.style.setProperty('--duration',Math.max(1.2,distance/60)+'s')
      el.classList.add('overflow')
    }
  }} onPointerLeave={e=>e.currentTarget.classList.remove('overflow')}>
    <i>{name.normalize('NFC')}</i></span>
}
