import { useLayoutEffect, useState } from 'react'

// Keep the last content until its own animation finishes, even when another menu opens.
export function usePresence<T>(value:T, duration=150) {
  const [last,keep]=useState(value)
  const exiting=!!last && !value
  useLayoutEffect(()=>{
    if (value || !last || document.documentElement.dataset.motion==='off') return keep(value)
    const timer=setTimeout(()=>keep(value),duration+150)
    return ()=>clearTimeout(timer)
  },[value,last,duration])
  return {
    content:value || last,
    props:{
      inert:exiting,
      'data-exit':exiting,
      onAnimationEnd:(event:React.AnimationEvent)=>{
        if(exiting && (event.target===event.currentTarget || (event.target as Element).parentElement===event.currentTarget)
          && !event.nativeEvent.pseudoElement && event.animationName.endsWith('Out')) keep(value)
      }
    }
  }
}
