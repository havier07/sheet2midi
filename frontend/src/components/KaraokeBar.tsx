import { SelectDropdown } from './SelectDropdown'
import { useEffect, useMemo, useState } from 'react'
import type { AudioClockMaster } from '../player/AudioClockMaster'
import { upper, type Lyric, type SyncMap } from '../player/score'

const roles = {primary:'Lời gốc', translation:'Bản dịch', romanization:'Phiên âm'}
export function rtl(text: string) { return /[\p{Script=Arabic}\p{Script=Hebrew}]/u.test(text) }

function phrases(sync: SyncMap, role: string) {
  const lines: Lyric[][] = []
  let length = 0
  for (const l of sync.lyrics.filter(l => l.line_role === role).sort((a,b) => a.start_ms - b.start_ms)) {
    const last = lines.at(-1)?.at(-1)
    // S1C has already resolved repeat passes. Infer boundaries only without line IDs.
    if (!last || l.verse !== last.verse || l.line_id !== last.line_id ||
        sync.events[l.event_idx].repeat_pass !== sync.events[last.event_idx].repeat_pass ||
        (!l.line_id && (length + l.text.length > 34 || l.start_ms - last.end_ms > 650 ||
        rtl(l.text) !== rtl(last.text) || /[.!?。！？]$/u.test(last.text)))) {
      lines.push([])
      length = 0
    }
    lines.at(-1)!.push(l)
    length += l.text.length + 1
  }
  return lines
}

export default function KaraokeBar({sync,clock,seek}: {sync: SyncMap; clock: AudioClockMaster; seek:(ms:number)=>void}) {
  const layers = useMemo(() => [...new Set(sync.lyrics.map(l => l.line_role))], [sync])
  const [role, setRole] = useState(layers.includes('primary') ? 'primary' : layers[0])
  const lines = useMemo(() => phrases(sync,role), [sync, role])
  const [, refresh] = useState(0)
  useEffect(() => clock.subscribe(() => refresh(i => i+1)), [clock])
  const index = Math.max(0,upper(lines, clock.time, line => line[0].start_ms)-1)
  const line = lines[index]
  if (!line) return null
  function words(row: Lyric[]) {
    return <div dir={rtl(row[0].text) ? 'rtl':'auto'}>{row.map(l =>
      <bdi key={l.event_idx + l.mei_syl_id}>
        <button className={clock.singing.has(l) ? 'sung':''} onClick={()=>seek(l.start_ms)}>
          {l.furigana ? <ruby>{l.text}<rt>{l.furigana}</rt></ruby> : l.text}
        </button>{' '}
      </bdi>)}</div>
  }
  return <aside className="karaoke">
    <small>Lời {line[0].verse}</small>
    {layers.length > 1 && <SelectDropdown aria-label="Tầng lời" value={role}
      onChange={e => setRole(e.target.value as Lyric['line_role'])}>
      {layers.map(k => <option key={k} value={k}>{roles[k]}</option>)}</SelectDropdown>}
    <section>{words(line)}{lines[index+1] && words(lines[index+1])}</section>
  </aside>
}
