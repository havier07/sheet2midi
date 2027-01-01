import { useLayoutEffect, useRef, type ComponentPropsWithRef } from 'react'

export function AnimatedPopover({children,...props}:ComponentPropsWithRef<'div'>) {
  return <div {...props}><div className="surface">{children}</div></div>
}

export function AnimatedModal({children,...props}:React.ComponentPropsWithoutRef<'dialog'>) {
  const ref=useRef<HTMLDialogElement>(null)
  useLayoutEffect(()=>{
    const dialog=ref.current!
    dialog.showModal()
    return ()=>dialog.close()
  },[])
  return <dialog ref={ref} {...props}><div className="surface">{children}</div></dialog>
}
