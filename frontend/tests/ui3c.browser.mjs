import assert from 'node:assert/strict'
import {chromium} from 'playwright-core'
import {preview} from 'vite'

const server=await preview({preview:{host:'127.0.0.1',port:4225}})
const browser=await chromium.launch({channel:'chrome'})
try {
  const page=await browser.newPage({viewport:{width:1440,height:900}})
  page.setDefaultTimeout(12000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/**',route=>{
    const job={job_id:'mock',sse_url:'/events',status_url:'/status',cache_hit:false}
    return route.fulfill({json:route.request().method()==='POST'?job:{}})
  })
  await page.addInitScript(()=>{
    window.EventSource=class {constructor(){window.source=this} close(){}}
    window.framesSent=[]
    window.Worker=class extends Worker {
      postMessage(d,...args) {
        if(d?.ms!==undefined) framesSent.push(d)
        super.postMessage(d,...args)
      }
    }
    const create=AudioContext.prototype.createAnalyser
    AudioContext.prototype.createAnalyser=function() {
      return window.analyser=create.call(this)
    }
    const query=matchMedia.bind(window)
    window.matchMedia=q=>q==='(display-mode: fullscreen)' && window.nativeFull?
      {matches:true,addEventListener(){},removeEventListener(){}}:query(q)
  })
  const el=s=>page.locator(s)
  const button=name=>page.getByRole('button',{name,exact:true})
  const press=k=>page.keyboard.press(k)
  await page.goto(server.resolvedUrls.local[0])
  await el('.engraving svg').first().waitFor()
  await el('.status').waitFor({state:'hidden'})
  const fullscreen=el('.zoom button:last-child')
  await button('Phóng to').click()
  const zoom=button('Khôi phục 100%')
  assert.equal(await zoom.getAttribute('data-tooltip'),'Vừa chiều rộng / Đặt lại 100%')
  await zoom.click()
  assert.equal(await zoom.innerText(),'100%')
  await fullscreen.click()
  await el('.zoom .lucide-minimize').waitFor()
  assert.ok(await page.evaluate(()=>!!document.fullscreenElement))
  await press('Escape')
  await el('.zoom .lucide-maximize').waitFor()
  await press('F11')
  await el('.zoom .lucide-minimize').waitFor()
  await press('F11')
  await el('.zoom .lucide-maximize').waitFor()
  await page.evaluate(()=>{window.nativeFull=true;dispatchEvent(new Event('resize'))})
  await button('Thoát toàn màn hình (Esc / F11)').click()
  await el('.hud').filter({hasText:'Nhấn F11'}).waitFor()
  await page.evaluate(()=>{window.nativeFull=false;dispatchEvent(new Event('resize'))})
  await button('Toàn màn hình (F11)').waitFor()
  console.log('Fullscreen API, F11, Esc, simulated native fallback and fit verified')

  await el('.speed>button').click()
  const range=el('.speedRail input')
  const number=el('.speedMenu input[type=number]')
  assert.equal(await range.inputValue(),'1000')
  await number.fill('1.03')
  await number.press('Enter')
  await button('Tăng tốc độ').click()
  assert.equal(await number.inputValue(),'1.1')
  await button('Tăng tốc độ').click({modifiers:['Shift']})
  assert.equal(await number.inputValue(),'1.15')
  await number.hover()
  await page.mouse.wheel(0,90)
  await page.waitForFunction(()=>document.querySelector('.speed>button').value==='1.1')
  const plus=button('Tăng tốc độ')
  await plus.hover()
  await page.mouse.down()
  await page.waitForTimeout(620)
  await page.mouse.up()
  assert.ok(+await number.inputValue()>=1.3)
  const rail=await range.boundingBox()
  await page.mouse.click(rail.x+rail.width/2+4,rail.y+10)
  assert.equal(await number.inputValue(),'1')
  await page.keyboard.down('Shift')
  await page.mouse.move(rail.x+rail.width/2,rail.y+12)
  await page.mouse.down()
  await page.mouse.move(rail.x+rail.width/2+4,rail.y+12)
  await page.mouse.up()
  await page.keyboard.up('Shift')
  assert.ok(+await number.inputValue()>1 && +await number.inputValue()<=1.04)
  await range.dblclick({position:{x:40,y:12}})
  assert.equal(await number.inputValue(),'1')
  await press('Escape')
  console.log('Slider, Shift, grid, wheel, repeat and double click verified')

  const box=await el('.rollCanvas').boundingBox()
  const x=box.x+14,y=box.y+box.height/2
  await page.mouse.move(x,y)
  await page.mouse.down()
  await page.waitForFunction(()=>{
    if(!window.analyser) return false
    const data=new Float32Array(analyser.fftSize)
    analyser.getFloatTimeDomainData(data)
    return data.some(n=>Math.abs(n)>.0001)
  })
  await page.mouse.move(x,y+22,{steps:5})
  await page.mouse.up()
  assert.ok(await page.evaluate(()=>new Set(framesSent.map(f=>f.audition).filter(Number.isFinite)).size>=2))
  await button('Phát').click()
  await button('Tạm dừng').waitFor()
  await page.mouse.click(x,y)
  await page.waitForTimeout(1200)
  assert.match(await el('.fps').getAttribute('data-tooltip'),/Hz.*FPS/)
  await button('Tạm dừng').click()
  await page.waitForTimeout(250)
  const idle=await page.evaluate(()=>framesSent.length)
  await page.waitForTimeout(350)
  assert.equal(await page.evaluate(()=>framesSent.length),idle)
  assert.equal(await el('.fps').innerText(),'0 FPS')
  assert.match(await el('.fps').getAttribute('data-tooltip'),/Nhàn rỗi/)
  console.log('Audible piano, sliding, uninterrupted transport and zero idle frames verified')

  await el('.openJob').click()
  const zone=el('.fileZone')
  const list=el('dialog li')
  await el('dialog input[type=file]').setInputFiles([1,2].map(i=>({
    name:i+'.jpg',mimeType:'image/jpeg',buffer:Buffer.from([255,216,255,i])})))
  await list.first().dragTo(list.nth(1))
  assert.equal(await zone.getAttribute('data-ready'),'false')
  assert.deepEqual(await list.locator('span').allTextContents(),['2.jpg','1.jpg'])
  const transfer=await page.evaluateHandle(()=>{
    const dt=new DataTransfer()
    dt.items.add(new File([new Uint8Array([255,216,255,3])],'3.jpg',{type:'image/jpeg'}))
    return dt
  })
  const drag=(locator,event)=>locator.dispatchEvent(event,{dataTransfer:transfer})
  await drag(el('dialog h2'),'dragenter')
  await drag(list.first(),'dragenter')
  await drag(el('dialog h2'),'dragleave')
  assert.equal(await zone.innerText(),'Thả tệp vào đây để thêm')
  assert.equal(await zone.evaluate(z=>getComputedStyle(z).borderStyle),'solid')
  await drag(list.first(),'drop')
  assert.equal(await zone.getAttribute('data-ready'),'false')
  assert.deepEqual(await list.locator('span').allTextContents(),['2.jpg','1.jpg','3.jpg'])
  await el('.convert').click()
  await page.waitForFunction(()=>!!window.source)
  await page.evaluate(()=>source.onmessage({data:JSON.stringify({
    status:'running',seq_id:1,stage:'OMR_RECOGNITION',message:'Trang 1/3',progress:20,
    created_at:new Date().toISOString(),elapsed_seconds:28,eta_seconds:0,
    stage_estimates:[1,2,3].map(i=>({stage:'omr_recognition',label:'Trang '+i,
      elapsed_seconds:i===1?28:0,estimated_seconds:20,status:i===1?'running':'pending'}))
  })}))
  await el('.timeBadge').filter({hasText:'vượt dự kiến'}).waitFor()
  assert.match(await el('.jobTotals strong').last().innerText(),/khoảng/)
  await button('Chạy ngầm').click()
  await el('dialog').waitFor({state:'detached'})
  assert.match(await el('.openJob').getAttribute('data-tooltip'),/Còn khoảng/)
  assert.deepEqual(errors,[])
  console.log('Reordering, nested external drop, page overrun and minimized ETA verified')
} finally {await browser.close();await server.close()}
