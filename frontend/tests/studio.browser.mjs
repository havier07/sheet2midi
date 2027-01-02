import assert from 'node:assert/strict'
import {chromium} from 'playwright-core'
import {preview} from 'vite'

const server=await preview({preview:{host:'127.0.0.1',port:4199}})
const browser=await chromium.launch({channel:'chrome'})
try {
  const page=await browser.newPage({viewport:{width:1280,height:800},deviceScaleFactor:1.25})
  const errors=[]
  page.setDefaultTimeout(12000)
  page.on('pageerror',e=>errors.push(e.message))
  await page.addInitScript(()=>{
    window.frames=[]
    window.Worker=class extends Worker {
      postMessage(data,...args) {
        if(data?.ms!==undefined) window.frames.push([performance.now(),data.ms,data.left])
        super.postMessage(data,...args)
      }
    }
    for(const fn of ['createWaveShaper','createDynamicsCompressor','createBiquadFilter','createConvolver']) {
      const method=AudioContext.prototype[fn]
      AudioContext.prototype[fn]=function(...args) {
        const node=method.apply(this,args)
        ;(window[fn]??=[]).push(node)
        return node
      }
    }
  })
  await page.route('**/api/health',r=>r.fulfill({json:{
    limits:{max_pages:2,max_images:2,max_upload_bytes:1000000,supported_extensions:['pdf']},
    eta:{pdf:20,image:20,symbolic:1}
  }}))
  await page.route('**/api/jobs/cache-check*',r=>r.fulfill({json:{cache_hit:true}}))
  await page.goto(server.resolvedUrls.local[0])
  await page.locator('.engraving svg').first().waitFor()
  await page.locator('.status').waitFor({state:'hidden'})
  const seek=page.getByLabel('Tua bản nhạc')
  const duration=Number(await seek.getAttribute('max'))
  const press=key=>page.keyboard.press(key)
  const position=ms=>page.waitForFunction(ms=>Math.abs(+document.querySelector('.seekTrack input').value-ms)<=2,ms)
  for(let i=0;i<10;i++) {
    await press(String(i))
    await position(duration*i/10)
  }
  await press('4')
  await position(duration*.4)
  await press('ArrowRight')
  await position(duration*.4+5000)
  await press('ArrowLeft')
  await position(duration*.4)
  await press('Shift+ArrowRight')
  await page.waitForFunction(()=>document.querySelector('.hud')?.textContent.startsWith('Ô '))
  await press('m')
  assert.equal(await page.locator('.master input').inputValue(),'0')
  await press('m')
  await press('ArrowUp')
  assert.equal(await page.locator('.master input').inputValue(),'190')
  await press(']')
  assert.equal(await page.locator('.speed>button').getAttribute('value'),'1.1')
  await press('[')
  await press('p')
  await page.locator('.roll').waitFor({state:'detached'})
  await press('p')
  await page.locator('.roll').waitFor()
  await press('?')
  await page.locator('.help').waitFor()
  await press('Escape')
  await page.locator('.help').waitFor({state:'detached'})
  await seek.hover()
  await page.locator('.seekHint').waitFor()
  assert.match(await page.locator('.seekHint').innerText(),/Ô .+ · \d+:\d+/)
  await page.locator('.barBadge').click()
  await press('9')
  await press('Enter')
  await position(21818.176)
  await page.locator('.master input').press('End')
  await page.locator('.tune').click()
  await page.getByLabel('Chế độ âm thanh').selectOption('hall')
  await page.getByRole('switch',{name:'Smart Bass Boost'}).click()
  await page.getByRole('switch',{name:'Máy đếm nhịp'}).click()
  await page.getByRole('switch',{name:'Chia phách'}).click()
  await page.locator('.brand').click()
  await page.evaluate(()=>window.frames.length=0)
  await press('Space')
  await page.getByRole('button',{name:'Tạm dừng',exact:true}).waitFor()
  await page.waitForTimeout(600)
  const report=await page.evaluate(()=>({
    frames:window.frames,clip:window.createWaveShaper.at(-1).curve.at(-1),
    ratio:window.createDynamicsCompressor.at(-1).ratio.value,
    room:window.createConvolver.at(-1).buffer?.duration,
    bass:window.createBiquadFilter.find(b=>b.type==='lowshelf')?.gain.value,
    volume:document.querySelector('.master input').value,
    peak:document.querySelector('meter').value
  }))
  console.log('DSP & seek', {...report,frames:report.frames.slice(0,3)})
  assert.equal(report.volume,'400')
  assert.ok(report.ratio===20 && report.clip<1 && report.room>2 && report.bass>2.9 && report.peak<=1)
  const frames=report.frames
  assert.ok(frames.length>5 && Math.abs(frames[0][1]-21818.176)<100)
  assert.ok(frames.slice(1).every(([t,ms],i)=>ms>=frames[i][1] && Math.abs(ms-frames[i][1]-t+frames[i][0])<100))
  const box=await page.locator('.rollCanvas').boundingBox()
  await page.mouse.move(600,box.y+60)
  await page.mouse.down()
  await page.mouse.move(250,box.y+70,{steps:5})
  await page.mouse.up()
  await page.locator('.follow').waitFor()
  const before=await page.evaluate(()=>window.frames.at(-1))
  await page.waitForTimeout(200)
  const after=await page.evaluate(()=>window.frames.at(-1))
  assert.equal(before[2],after[2])
  assert.ok(after[1]>before[1] && after[1]-before[1]<500)
  await press('f')
  await page.waitForTimeout(360)
  const [,ms,left]=await page.evaluate(()=>window.frames.at(-1))
  assert.ok(Math.abs(ms-left-3600)<1)
  const head=box.x+48+(box.width-48)*.3
  const y=box.y+7
  const paused=page.getByRole('button',{name:'Phát',exact:true})
  const playing=page.getByRole('button',{name:'Tạm dừng',exact:true})
  await page.mouse.move(head+10,y)
  await paused.waitFor()
  await page.waitForTimeout(90)
  const held=await seek.inputValue()
  await page.waitForTimeout(160)
  assert.equal(await seek.inputValue(),held)
  await page.mouse.move(head,box.y+40)
  await playing.waitFor()
  await page.mouse.move(head,y)
  await paused.waitFor()
  const start=Number(await seek.inputValue())
  await page.mouse.down()
  await page.mouse.move(head+100,y,{steps:6})
  await page.mouse.up()
  await playing.waitFor()
  await page.waitForTimeout(100)
  assert.ok(Number(await seek.inputValue())>start+800)
  await page.mouse.move(head+1,y)
  await paused.waitFor()
  await page.mouse.down()
  await page.mouse.move(head+3,y)
  await page.mouse.up()
  await playing.waitFor()
  await page.mouse.move(head+2,y)
  assert.ok(await playing.isVisible())
  await page.mouse.move(head,box.y-5)
  await page.mouse.move(head,y)
  await paused.waitFor()
  await page.mouse.move(head,box.y-5)
  await playing.waitFor()
  await press('Space')
  await paused.waitFor()
  await page.mouse.move(head,y)
  await page.mouse.move(head,box.y+45)
  assert.ok(await paused.isVisible())
  await page.locator('.openJob').click()
  const file=page.locator('.jobPanel input[type=file]')
  const setPDF=text=>file.setInputFiles({name:'Tên dài '.repeat(16)+'.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.7 '+text)})
  await setPDF('/Encrypt 1 0 R')
  await page.locator('.preflight [role=alert]').waitFor()
  assert.ok(await page.locator('.convert').isDisabled())
  await setPDF('/Type /Page '.repeat(5))
  await page.locator('.jobPanel .filename').hover()
  await page.locator('.jobPanel .filename.overflow').waitFor()
  const loop=await page.locator('.jobPanel .filename b').evaluate(n=>{
    const a=n.getAnimations().find(a=>a.animationName==='marquee')
    const duration=a.effect.getTiming().duration
    a.pause()
    a.currentTime=duration*1.5
    return [getComputedStyle(n).animationIterationCount,n.offsetWidth/2/(duration/1000),
      new DOMMatrix(getComputedStyle(n).transform).e+n.offsetWidth/4,
      getComputedStyle(n,'::before').content===getComputedStyle(n,'::after').content]
  })
  assert.equal(loop[0],'infinite')
  assert.ok(Math.abs(loop[1]-45)<.1 && Math.abs(loop[2])<1 && loop[3],JSON.stringify(loop))
  await page.locator('.advanced summary').click()
  await setPDF('/Type /ObjStm')
  await page.getByText(/Chưa xác định được số trang/).waitFor()
  assert.ok(await page.getByLabel('Khoảng trang PDF').isVisible())
  await setPDF('/Type /Page '.repeat(5))
  await page.getByLabel('Khoảng trang PDF').fill('1,3')
  await page.getByText(/Đã có trong bộ nhớ đệm/).waitFor()
  assert.ok(await page.locator('.convert').isEnabled())
  await page.getByRole('button',{name:'Xóa tệp',exact:true}).click()
  assert.ok(await page.locator('.convert').isDisabled())
  assert.deepEqual(errors,[])
  console.log('Keyboard, playback pan, follow, pre-flight and marquee passed')
} finally {await browser.close();await server.close()}
