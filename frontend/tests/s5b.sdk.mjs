import assert from 'node:assert/strict'
import test from 'node:test'
import { createHash } from 'node:crypto'
import { Sheet2MidiClient } from '../src/sdk/sheet2midiClient.ts'

test('direct upload signs exact bytes and sends only references to FastAPI',async t=>{
  const client=new Sheet2MidiClient('https://api.invalid','private')
  const files=[new File(['first'],'ảnh.png'),new File(['second'],'p2.png')]
  let i=0
  t.mock.method(globalThis,'fetch',async(url,init)=>{
    const headers=new Headers(init.headers)
    if(url.startsWith('https://store.invalid/')) {
      assert.equal(headers.has('X-API-Key'),false)
      assert.equal(headers.has('Content-Length'),false)
      assert.equal(init.method,'PUT')
      assert.equal(init.body,files[i++])
      return new Response(null,{status:200})
    }
    assert.equal(headers.get('X-API-Key'),'private')
    if(url.endsWith('/uploads/presign')) {
      const hash=createHash('sha256').update(await files[i].text()).digest('hex')
      assert.deepEqual(JSON.parse(init.body),{content_length:files[i].size,sha256:hash})
      return Response.json({url:'https://store.invalid/'+i,upload_key:'incoming/'+i,
        headers:{'x-amz-meta-sha256':hash}})
    }
    assert.equal(url,'https://api.invalid/api/v1/jobs')
    assert.deepEqual(init.body.getAll('upload_key'),['incoming/0','incoming/1'])
    assert.equal(init.body.get('filename'),files[0].name)
    assert.ok([...init.body.values()].every(v=>typeof v==='string'))
    return Response.json({job_id:'done'})
  })
  assert.equal((await client.submitJob(files,{directUpload:true})).job_id,'done')
  assert.equal(i,2)
})
