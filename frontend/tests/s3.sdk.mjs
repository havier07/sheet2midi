import assert from 'node:assert/strict'
import test from 'node:test'
import { Sheet2MidiClient } from '../src/sdk/sheet2midiClient.ts'

test('SSE token, reconnect cursor, ETag fallback and If-Match',async t=>{
  const urls=[], calls=[]
  const job={sse_url:'/events?token=abc',status_url:'/status'}
  const client=new Sheet2MidiClient('https://example.invalid/','test')
  const seen=[]
  const started={status:'running',seq_id:1}
  const finished={status:'completed',seq_id:2}
  const original=globalThis.EventSource
  t.after(()=>{globalThis.EventSource=original})
  globalThis.EventSource=class {
    constructor(url) {
      urls.push(url)
      queueMicrotask(()=>{
        this.onmessage({data:JSON.stringify(started)})
        this.onerror()
      })
    }
    close(){}
  }
  t.mock.method(globalThis,'fetch',async(url,init)=>{
    calls.push({url,...init})
    if(calls.length===1) return Response.json(started,{headers:{ETag:'"v1"'}})
    if(calls.length===2) return new Response(null,{status:304})
    return Response.json(finished)
  })
  await new Promise((resolve,reject)=>{
    client.subscribeProgress(job,e=>{
      seen.push(e)
      if(e.status==='completed') resolve()
    },reject)
  })
  assert.deepEqual(seen,[started,finished])
  assert.equal(urls.length,3)
  assert.equal(urls[0].searchParams.get('token'),'abc')
  assert.equal(urls[2].searchParams.get('after_id'),'1')
  assert.equal(calls.length,3)
  assert.equal(calls[2].headers.get('If-None-Match'),'"v1"')
  assert.equal(calls[0].headers.get('X-API-Key'),'test')
  await client.patchScore('abc',7,{})
  assert.equal(calls[3].headers.get('If-Match'),'7')
  await client.cancelJob('abc')
  assert.equal(calls[4].method,'DELETE')
})
