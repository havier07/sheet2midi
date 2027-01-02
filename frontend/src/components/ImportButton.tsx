import {CircleAlert,FileUp,X} from 'lucide-react'
import {duration,type ImportState} from './JobProgressPanel'
import {AnimatedPopover} from './Motion'
import {usePresence} from './usePresence'

export function ImportButton({state,open,empty=false}:{state?:ImportState;open:()=>void;empty?:boolean}) {
  const {phase,event,estimate}=state??{}
  const percent=phase==='done'?100:Math.round(event?.progress??0)
  const remaining=estimate?.left??0
  const eta=remaining>0?'Còn khoảng '+duration(remaining):estimate?.finishing?'Đang hoàn tất…':'Đang ước tính…'
  const hint=phase==='running'?[percent+'%',event?.message||'Đang tải tệp…',eta].join(' · '):
    state?.message||'Nhập bản nhạc'
  return <button className="openJob" aria-label="Nhập bản nhạc" data-phase={phase}
    aria-description={state?hint:undefined} data-tooltip={hint} onClick={open}>
    <FileUp/>{phase==='failed'?<CircleAlert size={15}/>:state?<span>{percent}%</span>:empty?'Nhập bản nhạc':null}
    {state && phase!=='failed' && <i aria-hidden style={{transform:'scaleX('+percent/100+')'}}/>}
  </button>
}

export function ImportToast({state,open,hide}:{state?:ImportState;open:()=>void;hide:()=>void}) {
  const toast=usePresence(state)
  const value=toast.content
  return value && <AnimatedPopover className="importToast" role="status" {...toast.props}>
    <span>{value.message}</span>
    <button onClick={open}>{value.phase==='done'?'Mở ngay':'Xem chi tiết'}</button>
    <button aria-label="Ẩn thông báo" data-tooltip onClick={hide}><X size={16}/></button>
  </AnimatedPopover>
}
