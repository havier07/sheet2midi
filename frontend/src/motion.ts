export type MotionMode = 'full' | 'auto' | 'minimal' | 'off'
const key='sheet2midi.motion'

export function initializeMotion() {
  let mode:MotionMode='full'
  try {
    const stored=localStorage.getItem(key)
    if(stored==='auto' || stored==='minimal' || stored==='off') mode=stored
  } catch { /* Private browsing can disable storage. */ }
  document.documentElement.dataset.motion=mode
}

export function setMotion(mode:MotionMode) {
  document.documentElement.dataset.motion=mode
  try {localStorage.setItem(key,mode)} catch { /* Keep this session's preference. */ }
}

export function minimalMotion() {
  const mode=document.documentElement.dataset.motion
  return mode==='off' || mode==='minimal' || (mode==='auto' && matchMedia('(prefers-reduced-motion: reduce)').matches)
}
