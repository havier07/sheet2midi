import test from 'node:test'
import assert from 'node:assert/strict'
import {importPreflight,cacheCheck,selection,pdfCount} from '../src/utils/importPreflight.ts'
import {softClip} from '../src/audio/processing.ts'

const config={limits:{max_pages:3,max_upload_bytes:1024,max_images:2,supported_extensions:['pdf','png']},
  eta:{pdf:35,image:20,symbolic:.4}}
const signal=new AbortController().signal
const pdf=(text)=>new File(['%PDF-1.7\n',text],'test.pdf')
const check=(files,range='')=>importPreflight(files,config,range,signal)
test('Counts page objects, rejects bad ranges, avoids guesses for object streams',async()=>{
  const file=pdf('/Type/Pages '+('/Type /Page\n'.repeat(5)))
  assert.equal((await check([file])).blockingErrors.length,1)
  const partial=await check([file],'1,3-4')
  assert.equal(partial.pages,5)
  assert.equal(partial.selected,3)
  assert.deepEqual(partial.blockingErrors,[])
  assert.ok(partial.eta[0]<105 && partial.eta[1]>105)
  assert.equal(pdfCount('/Type/ObjStm /Type /Page'),null)
  assert.equal(pdfCount('/Pages'),null)
  for(const v of ['1-99999999','1,1','2-1','0','3-6','4,1','3,,4'])
    assert.throws(()=>selection(v,5,3))
  assert.ok((await check([pdf('/Encrypt 1 0 R')])).blockingErrors.length)
  assert.ok((await check([new File(['bad'],'fake.pdf')])).blockingErrors.length)
  assert.ok((await check([pdf('a'.repeat(2000))])).blockingErrors.length)
})
test('Low resolution warns, multi-page limits block and cancellation is observable',async()=>{
  const bytes=new Uint8Array(24)
  bytes.set([137,80,78,71,13,10,26,10])
  new DataView(bytes.buffer).setUint32(16,799)
  new DataView(bytes.buffer).setUint32(20,1400)
  const file=new File([bytes],'test.png')
  const r=await check([file])
  assert.deepEqual(r.blockingErrors,[])
  assert.match(r.warnings[0],/800/)
  assert.ok((await check([file,file,file])).blockingErrors.length)
  assert.ok((await check([file,pdf('')])).blockingErrors.length)
  await assert.rejects(importPreflight([file],config,'',AbortSignal.abort()),{name:'AbortError'})
})
test('Cache lookup uses original SHA-256 and API key',async t=>{
  t.mock.method(globalThis,'fetch',async(url,opts)=>{
    assert.equal(opts.headers['X-API-Key'],'test')
    assert.match(url,/content_hash=ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad&page_range=1-3/)
    return Response.json({cache_hit:true})
  })
  assert.equal(await cacheCheck([new File(['abc'],'file')],'1-3','','test',signal),true)
})
test('Soft clipping is bounded, symmetric, monotonic and linear for small samples',()=>{
  const curve=softClip()
  assert.ok(curve[0]>-1 && curve.at(-1)<1)
  assert.equal(curve[6144],.5)
  for(let i=1;i<curve.length;i++) {
    assert.ok(curve[i]>=curve[i-1])
    assert.ok(Math.abs(curve[i]+curve.at(-i-1))<1e-6)
  }
})
