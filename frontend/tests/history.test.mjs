import test from 'node:test'
import assert from 'node:assert/strict'
import {bindSteps,historyEntry} from '../src/components/editHistory.ts'

const row=(id,extra={})=>({note_id:id,pitch:60,duration_q:'1',lyrics:[],measure_id:'a',voice:'1',staff:'1',...extra})

test('Batched undo binds the inverse operations to the current revision',()=>{
  const edits=[{note_id:'a',op:'UPDATE_PITCH',pitch:61},{note_id:'b',op:'UPDATE_LYRIC',text:'mới',verse:'1'}]
  const record=historyEntry([row('a'),row('b',{lyrics:[{verse:'1',text:'cũ'}]})],edits,0,1)
  const current=[row('v2a'),row('v2b')]
  assert.deepEqual(bindSteps(record.backward,current),[
    {note_id:'v2b',op:'UPDATE_LYRIC',text:'cũ',verse:'1'},
    {note_id:'v2a',op:'UPDATE_PITCH',pitch:60}
  ])
  assert.deepEqual(bindSteps(record.forward,current).map(e=>e.note_id),['v2a','v2b'])
})

test('Undo restores a rest on the right side of the correct voice boundary',()=>{
  const rest=row('b',{pitch:null,rest:true,duration_q:'1/4'})
  const deletion=[{op:'DELETE_EVENT',note_id:'b'}]
  for(const [rows,index,position] of [[[row('a'),rest],1,'after'],[[rest,row('a')],0,'before']]) {
    const record=historyEntry(rows,deletion,index,0)
    assert.deepEqual(bindSteps(record.backward,[row('v2')]),[
      {op:'INSERT_REST',note_id:'v2',position,duration_q:'1/4'}
    ])
  }
  assert.equal(historyEntry([row('a',{voice:'2'}),rest],deletion,1,0),null)
})
