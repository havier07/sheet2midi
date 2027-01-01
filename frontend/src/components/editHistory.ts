import type { EditableEvent } from '../player/score'
import type { ScoreEdit } from '../sdk/sheet2midiClient'

export const durations=['4','2','1','1/2','1/4','1/8','1/16']

// MusicXML IDs belong to one revision. Undo/redo runs strictly in stack order,
// so the editor rows are in the same order when replaying a particular side.
type Step={index:number; edit:ScoreEdit}
export interface HistoryEntry {
  forward:Step[]
  backward:Step[]
  before:number
  after:number
  lyrics?:EditableEvent['lyrics']
}

export function bindSteps(steps:Step[],items:EditableEvent[]):ScoreEdit[] {
  return steps.map(({index,edit})=>({...edit,note_id:items[index].note_id}))
}

export function adjacentAnchor(items:EditableEvent[],index:number) {
  const here=items[index]
  return [index+1,index-1].find(i=>items[i]?.measure_id===here.measure_id &&
    items[i].voice===here.voice && items[i].staff===here.staff)
}

export function historyEntry(items:EditableEvent[],batch:ScoreEdit[],before:number,after:number):HistoryEntry|null {
  const forward=batch.map(edit=>({edit,index:items.findIndex(i=>i.note_id===edit.note_id)}))
  const backward:Step[]=[]
  const entry:HistoryEntry={forward,backward,before,after}
  const last=batch.at(-1)!
  for(const {edit,index} of forward) {
    const original=items[index]
    const note_id=original.note_id
    switch(edit.op) {
      case 'UPDATE_PITCH':
        if(original.pitch===null) return null
        backward.unshift({index,edit:{op:'UPDATE_PITCH',note_id,pitch:original.pitch}})
        break
      case 'UPDATE_DURATION':
        if(!durations.includes(original.duration_q)) return null
        backward.unshift({index,edit:{op:'UPDATE_DURATION',note_id,duration_q:original.duration_q}})
        break
      case 'UPDATE_LYRIC':
        backward.unshift({index,edit:{...edit,text:original.lyrics.find(l=>l.verse===edit.verse)?.text??''}})
        break
      case 'TOGGLE_TIE':
        backward.unshift({index,edit})
        break
      case 'INSERT_REST':
      case 'INSERT_NOTE':
        if(last.op!=='DELETE_EVENT') backward.unshift({index:after,edit:{op:'DELETE_EVENT',note_id}})
        break
      case 'DELETE_EVENT':
        if(original.rest) {
          const anchor=adjacentAnchor(items,index)
          if(anchor===undefined) return null
          const before=anchor>index
          backward.push({index:before?index:anchor,edit:{op:'INSERT_REST',note_id,
            duration_q:original.duration_q,position:before?'before':'after'}})
          break
        }
        if(original.pitch===null || !durations.includes(original.duration_q)) return null
        backward.push({index,edit:{op:'INSERT_NOTE',note_id,pitch:original.pitch,duration_q:original.duration_q}},
          {index,edit:{op:'DELETE_EVENT',note_id}})
        entry.lyrics=original.lyrics
        break
    }
  }
  return entry
}
