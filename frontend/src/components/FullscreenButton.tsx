import {useEffect,useState} from 'react'
import {Maximize,Minimize} from 'lucide-react'

const native=()=>matchMedia('(display-mode: fullscreen)').matches
const active=()=>!!document.fullscreenElement || native()

export function FullscreenButton({hint}:{hint:(text:string)=>void}) {
  const [full,setFull]=useState(active)
  async function toggle() {
    try {
      if(document.fullscreenElement) await document.exitFullscreen()
      else if(native()) hint('Nhấn F11 để thoát toàn màn hình của trình duyệt')
      else await document.documentElement.requestFullscreen()
    } catch {
      hint('Hãy dùng F11 trên trình duyệt để đổi chế độ toàn màn hình')
    }
    setFull(active())
  }
  useEffect(()=>{
    const mode=matchMedia('(display-mode: fullscreen)')
    const sync=()=>setFull(active())
    function key(e:KeyboardEvent) {
      if(e.key==='F11' && !e.altKey && !e.ctrlKey && !e.metaKey) {
        // Only the browser can leave its own native fullscreen mode.
        if(!document.fullscreenElement && (native() || !document.fullscreenEnabled)) return
        e.preventDefault()
        if(!e.repeat) void toggle()
      } else if(e.key==='Escape' && document.fullscreenElement && !document.querySelector('dialog[open]')) {
        e.preventDefault()
        void toggle()
      }
    }
    sync()
    document.addEventListener('fullscreenchange',sync)
    mode.addEventListener('change',sync)
    window.addEventListener('resize',sync)
    window.addEventListener('keydown',key,true)
    return ()=>{
      document.removeEventListener('fullscreenchange',sync)
      mode.removeEventListener('change',sync)
      window.removeEventListener('resize',sync)
      window.removeEventListener('keydown',key,true)
    }
  },[])
  return <button aria-pressed={full} data-tooltip aria-label={full?'Thoát toàn màn hình (Esc / F11)':'Toàn màn hình (F11)'}
    onClick={()=>void toggle()}>{full?<Minimize/>:<Maximize/>}</button>
}
