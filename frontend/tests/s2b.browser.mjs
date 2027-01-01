// Run after npm run build. Uses the installed Chrome, no downloaded browser or server.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {createServer} from 'node:http'
import {preview} from 'vite'
import {chromium} from 'playwright-core'
import {Settings,importer,exporter} from '@coderline/alphatab'

const server=await preview({preview:{host:'127.0.0.1',port:4173,strictPort:true,
  ...(process.env.S2B_API?{proxy:{'/api':process.env.S2B_API}}:{})}})
const base=server.resolvedUrls.local[0]
const host=createServer((_,res)=>{
  res.setHeader('Content-Type','text/html')
  res.end('<script>window.events=[];onmessage=e=>events.push(e.data)</script><iframe width="680" height="420" allow="autoplay" src="'+base+'embed?job_id=g04"></iframe>')
})
await new Promise(resolve=>host.listen(4174,'127.0.0.1',resolve))
const browser=await chromium.launch({channel:'chrome',headless:true})
const errors=[]
const measurements=[]
const page=await browser.newPage({viewport:{width:1280,height:800}})
// The sandbox is standalone unless the caller provides a local API for integration.
if(!process.env.S2B_API) await page.route('**/api/jobs/cache',route=>route.fulfill({json:{items:[],total_bytes:0}}))
page.setDefaultTimeout(10000)
page.on('pageerror',e=>errors.push(e.message))
page.on('console',m=>{
  if (m.type()==='error' || m.type()==='warning') {
    console.log(m.type(),m.text().slice(0,220))
    if (m.type()==='error') errors.push(m.text())
  }
})
page.on('response',r=>{if (r.status()>=400) console.log('HTTP',r.status(),r.url())})
await page.addInitScript(()=>{
  window.framesDrawn=[]
  window.renderSamples=[]
  window.transport=[]
  let sent=0

  const create=AudioContext.prototype.createDynamicsCompressor
  AudioContext.prototype.createDynamicsCompressor=function(){
    return window.limiter=create.call(this)
  }
  const connect=AudioNode.prototype.connect
  AudioNode.prototype.connect=function(...args){
    if (args[0] instanceof DynamicsCompressorNode) window.master=this
    return connect.apply(this,args)
  }
  window.Worker=class extends Worker {
    postMessage(data,...args) {
      if(data?.ms!==undefined) {
        sent=performance.now()
        window.transport.push([document.timeline.currentTime,data.ms,data.left,document.querySelector('.play')?.getAttribute('aria-label')])
      }
      return super.postMessage(data,...args)
    }
    constructor(...args) {
      super(...args)
      this.addEventListener('message',({data})=>{
        if (data==='drawn') {
          window.framesDrawn.push(performance.now())
          window.renderSamples.push(performance.now()-sent)
        }
      })
    }
  }
})
const button=title=>page.getByRole('button',{name:title,exact:true})
const roll=page.locator('.rollCanvas')
const wait=ms=>page.waitForTimeout(ms)
const screenshot=async name=>{
  if (process.env.S2B_SCREENSHOTS) await page.screenshot({path:process.env.S2B_SCREENSHOTS+'/'+name+'.png'})
}
async function open(id) {
  await button('Chọn bản nhạc').click()
  await page.locator('.library button').filter({has:page.getByText(id,{exact:true})}).click()
  await page.locator('.engraving svg').first().waitFor()
  await page.locator('.status').waitFor({state:'hidden'})
}
async function position(ms) {
  await page.waitForFunction(ms=>Math.abs(+document.querySelector('.scrubber input').value-ms)<1,ms)
}
async function bench(id) {
  await position(0)
  await page.evaluate(()=>window.transport.length=0)
  await button('Phát').click()
  await button('Tạm dừng').waitFor()
  await wait(450)
  const raw=await page.evaluate(()=>window.transport)
  // Resizing or seeking while the bank loads can redraw the paused canvas.
  // Check all positions, then compare frame deltas only during playback.
  const samples=raw.filter(s=>s[3]==='Tạm dừng')
  assert.ok(raw.every(s=>s[3]==='Tạm dừng' || Math.abs(s[1])<100),JSON.stringify(raw.slice(0,6)))
  assert.ok(samples.length>3)
  const rate=Number(await page.locator('.speed>button').getAttribute('value'))
  const residuals=samples.slice(1).map(([t,ms],i)=>Math.abs(ms-samples[i][1]-(t-samples[i][0])*rate))
  const jump=Math.max(...residuals)
  console.log('startup ms',samples[0][1],'max step residual',jump)
  assert.ok(Math.abs(samples[0][1])<100 && jump<100,JSON.stringify(samples.slice(0,8)))
  assert.ok(samples.slice(1).every((s,i)=>s[1]>=samples[i][1]))
  await page.evaluate(()=>{window.framesDrawn.length=0;window.renderSamples.length=0})
  await wait(2350)
  const fps=await page.evaluate(()=>{
    const t=window.framesDrawn
    return 1000*(t.length-1)/(t.at(-1)-t[0])
  })
  console.log(id,'worker FPS',fps.toFixed(2),await page.evaluate(()=>{
    const t=window.framesDrawn
    return {n:t.length,p95ms:window.renderSamples.sort((a,b)=>a-b)[Math.floor(t.length*.95)],gaps:t.slice(1).map((v,i)=>Math.round(v-t[i])).filter(x=>x>24).slice(0,20),
      raf:document.querySelector('.fps').textContent,ms:document.querySelector('.scrubber input').value}
  }))
  measurements.push({id,fps})
  await button('Tạm dừng').click()
}

try {
  await page.goto(base)
  await page.locator('.engraving svg').first().waitFor()
  await page.locator('.status').waitFor({state:'hidden'})
  await screenshot('studio')
  await page.getByText('[Chorus]',{exact:true}).first().click()
  await position(21818.176)
  assert.equal(await page.locator('.rollBar [aria-current]').innerText(),'[Chorus]')
  const grip=await page.locator('.grip').boundingBox()
  const original=(await roll.boundingBox()).height
  await page.mouse.move(640,grip.y+4)
  await page.mouse.down()
  await page.mouse.move(640,grip.y-56)
  await page.mouse.up()
  assert.equal((await roll.boundingBox()).height,original+60)
  for (const id of ['g04','g06']) {
    await open(id)
    const sync=JSON.parse(readFileSync('public/sandbox/'+id+'/sync_map.json','utf8'))
    const last=sync.events.at(-1)
    assert.equal(await roll.getAttribute('data-renderer'),'worker')
    await page.locator('.rollBar nav button').last().click()
    await position(last.start_ms)
    assert.ok(await page.locator('g.note.active').count())
    await page.locator('g.note .notehead').first().click()
    await position(0)
    const b=await roll.boundingBox()
    const px=f=>b.x+48+(b.width-48)*f
    // Clicking or panning on a note must leave the cursor alone.
    const pitches=sync.events.map(n=>n.pitch)
    const min=Math.min(...pitches), max=Math.max(...pitches)
    const height=Math.min(15,(b.height-21)/Math.max(12,max-min+5))
    const y=b.y+21+(b.height-21)/2+((max+min)/2-last.pitch)*height
    await page.mouse.click(px(.9),y)
    await wait(75)
    await position(0)
    await page.mouse.move(px(.7),y)
    await page.mouse.down()
    await page.mouse.move(px(.4),y,{steps:5})
    await page.mouse.up()
    await position(0)
    await page.locator('.follow').waitFor()
    await page.keyboard.press('f')
    await page.locator('.follow').waitFor({state:'hidden'})
    await wait(300)
    await page.mouse.move(px(.2),b.y+8)
    await page.mouse.down()
    await page.mouse.move(px(.75),b.y+8,{steps:8})
    await page.mouse.up()
    await position(last.end_ms*.75)
    await screenshot(id)
    await button('Về đầu').click()
    if (id==='g06') {
      await button('Tốc độ').click()
      await button('0.25×').click()
      await page.keyboard.press('Escape')
    }
    await bench(id)
    assert.deepEqual(await page.evaluate(()=>[Math.round(window.master.gain.value*100),window.limiter.ratio.value]),[id==='g04'?180:0,20])
    const volume=page.getByLabel('Master Volume')
    await volume.press('End')
    await page.waitForFunction(()=>window.master.gain.value>3.99)
    await volume.press('Home')
    await page.waitForFunction(()=>window.master.gain.value<.01)
  }
  await button('Tùy chỉnh').click()
  await page.getByRole('button',{name:/Solo .* 9$/,exact:true}).click()
  await button('Đóng').click()
  await button('Phóng to dọc').click()
  await button('Phóng to ngang').click()
  await button('Piano Roll').click()
  assert.equal(await roll.count(),1)
  await roll.waitFor({state:'detached'})
  assert.equal(await roll.count(),0)
  await button('Piano Roll').click()
  await page.setViewportSize({width:390,height:720})
  await wait(400)
  await screenshot('mobile')
  await page.setViewportSize({width:1280,height:800})

  const tex=new importer.AlphaTexImporter()
  tex.initFromString('0.6 2.5 2.4 0.3 | 1.2 0.1 0.2 0.6',new Settings())
  const gp=new exporter.Gp7Exporter().export(tex.readScore())
  const writes=[]
  page.on('request',r=>{ if (r.method()!=='GET') writes.push(r.url()) })
  await page.evaluate(bytes=>{
    const transfer=new DataTransfer()
    transfer.items.add(new File([new Uint8Array(bytes)],'test.gp'))
    document.querySelector('main').dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:transfer}))
  },Array.from(gp))
  await page.locator('.tabScroll svg').first().waitFor()
  await screenshot('gp')
  await button('Phát').click()
  await button('Tạm dừng').waitFor()
  await wait(400)
  await button('Dừng').click()
  await button('Về phòng nhạc').click()
  if (process.env.GP_FIXTURES) for (const ext of ['gp3','gp4','gp5','gpx']) {
    await page.locator('input[type=file]').setInputFiles(process.env.GP_FIXTURES+'/test.'+ext)
    await page.locator('.tabScroll svg').first().waitFor()
    await button('Phát').click()
    await button('Tạm dừng').waitFor()
    console.log('AlphaSynth',ext)
    await button('Về phòng nhạc').click()
  }
  assert.deepEqual(writes,[])

  await page.goto('http://127.0.0.1:4174/host')
  const command=data=>page.evaluate(([data,url])=>document.querySelector('iframe').contentWindow.postMessage(data,url),[data,base])
  const event=async(type,id,ms,playing)=>page.waitForFunction(([type,id,ms,playing])=>window.events.some(e=>
    e.type===type && e.job_id===id && (ms===null || e.ms===ms) && (playing===null || e.playing===playing)),[type,id,ms??null,playing??null])
  await event('ready','g04')
  await command({type:'seek',ms:12345})
  await event('progress','g04',12345,false)
  await page.mouse.click(750,250)
  await command({type:'play'})
  await event('progress','g04',null,true)
  await command({type:'pause'})
  await page.waitForFunction(()=>window.events.at(-1).playing===false)
  await command({type:'loadJob',job_id:'g06'})
  await event('ready','g06')
  await wait(600)
  await screenshot('embed')
  console.log('embed play, pause, seek, loadJob OK')
  await page.route('**/api/v1/jobs/job-123/artifacts/*',r=>r.fulfill({path:'public/sandbox/g04/'+r.request().url().split('/').at(-1)}))
  await command({type:'loadJob',job_id:'job-123'})
  await event('ready','job-123')
  await command({type:'loadJob',job_id:'../blocked'})
  await event('error','job-123')
  // Render a long, repeated event stream while the original MIDI supplies the clock.
  const sync=JSON.parse(readFileSync('public/sandbox/long/sync_map.json','utf8'))
  const meta=JSON.parse(readFileSync('public/sandbox/long/timeline.json','utf8'))
  const duration=meta.end*sync.tempo_map[0].us_per_qn/(1000*sync.ppqn)
  const repeat=7
  sync.events=Array.from({length:repeat},(_,i)=>sync.events.map(n=>({...n,
    start_ms:n.start_ms+duration*i,end_ms:n.end_ms+duration*i,
    start_tick:n.start_tick+meta.end*i,end_tick:n.end_tick+meta.end*i}))).flat()
  meta.bars=Array.from({length:repeat},(_,i)=>meta.bars.map(b=>({...b,tick:b.tick+meta.end*i}))).flat()
  meta.end*=repeat
  assert.ok(sync.events.length>10000)
  await page.route('**/sandbox/long/sync_map.json',r=>r.fulfill({json:sync}))
  await page.route('**/sandbox/long/timeline.json',r=>r.fulfill({json:meta}))
  await page.goto(base)
  await open('long')
  await button('Tốc độ').click()
  await button('1×').click()
  await page.keyboard.press('Escape')
  await bench(sync.events.length+' events')
  await page.addInitScript(()=>{HTMLCanvasElement.prototype.transferControlToOffscreen=undefined})
  await page.goto(base)
  await open('g03')
  assert.equal(await roll.getAttribute('data-renderer'),'main')
  await page.locator('.rollBar nav button').nth(2).click()
  await position(1000)
  assert.equal(await page.locator('.sung').innerText(),'Hai')
  await page.locator('.rollBar nav button').first().click()
  await position(0)
  assert.equal(await page.locator('.sung').innerText(),'Một')
  await page.locator('.karaoke').getByText('Hai',{exact:true}).click()
  await position(1000)
  assert.equal(await page.locator('.sung').innerText(),'Hai')
  assert.deepEqual(errors,[])
  for (const {id,fps} of measurements) assert.ok(fps>=58,id+' below 58 FPS')
} finally {
  host.close()
  await browser.close()
  await server.close()
}
