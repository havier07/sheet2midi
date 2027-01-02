import type {Progress} from '../sdk/sheet2midiClient'

export type Source = 'pdf'|'image'
const key=(source:Source)=>'sheet2midi.secondsPerPage.'+source
export function historySeconds(source:Source) {
  try {
    const value=Number(localStorage.getItem(key(source)))
    if(value>0 && value<3600) return value
  } catch { /* Storage is optional. */ }
}

export function rememberSpeed(event:Progress,source:Source) {
  const pages=event.stage_estimates?.filter(r=>r.stage==='omr_recognition' && r.status==='completed').length
  if(!pages || !event.elapsed_seconds || !event.status.startsWith('completed')) return
  const seconds=event.elapsed_seconds/pages
  const old=historySeconds(source)??seconds
  try {localStorage.setItem(key(source),String(.7*old+.3*seconds))} catch {}
}

const limit=(ratio:number)=>Math.min(3.5,Math.max(.4,ratio))
export function timing(event:Progress,now:number,previous?:number,calibrate=true) {
  const running=event.status==='running'
  const stamp=Date.parse(event.created_at??'')
  const delta=running && Number.isFinite(stamp)?Math.max(0,(now-stamp)/1000):0
  const rows=event.stage_estimates??[]
  const active=rows.find(r=>r.status==='running')
  const spent=(active?.elapsed_seconds??0)+delta
  const budget=active?.estimated_seconds??0
  let actual=0,expected=0,pending=0
  for(const row of rows) {
    if(row.status==='completed') {
      actual+=row.elapsed_seconds
      expected+=row.estimated_seconds
    } else if(row.status==='pending') pending+=row.estimated_seconds
  }
  // Elapsed time only bounds the active step from below. A fresh start
  // gives no evidence of a fast machine. Dampen short preprocessing steps.
  const completed=(actual+3)/(expected+3)
  const observed=budget?Math.max(completed,spent/budget):completed
  const scaleRatio=!calibrate && previous!==undefined?previous:limit(.65*(previous??1)+.35*limit(observed))
  const finishing=running && event.progress>=95 && !rows.some(r=>r.status==='pending')
  const tail=active && !finishing?Math.min(10,Math.max(1,budget*.1)):0
  const current=active?Math.max(tail,budget*scaleRatio-spent):0
  const left=rows.length?current+pending*scaleRatio:Math.max(0,(event.eta_seconds??0)-delta)
  return {scaleRatio,delta,elapsed:(event.elapsed_seconds??0)+delta,left,finishing:finishing && left<=0}
}
export type TimingSnapshot=ReturnType<typeof timing>
