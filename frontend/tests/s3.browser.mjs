// Run against scripts/dev.ps1 after compiling g06 into tmp_out/s3-g06.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {chromium} from 'playwright-core'

const browser=await chromium.launch({channel:'chrome',headless:true})
try {
  const page=await browser.newPage({viewport:{width:1280,height:720}})
  page.setDefaultTimeout(15000)
  const errors=[]
  page.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
  page.on('console',m=>{if(m.type()==='error') console.log(m.text())})
  page.on('response',r=>{if(r.status()>=400) console.log(r.status(),r.url().split('?')[0])})
  await page.goto(process.env.S3_URL??'http://localhost:5173/')
  await page.locator('.grip').waitFor()
  for(const [width,height] of [[1280,720],[390,640]]) {
    await page.setViewportSize({width,height})
    const grip=await page.locator('.grip').boundingBox()
    await page.mouse.move(grip.x+60,grip.y+4)
    await page.mouse.down()
    await page.mouse.move(60,180,{steps:8})
    await page.mouse.up()
    await page.locator('.picker>button').click()
    const overlap=await page.evaluate(()=>{
      const menu=document.querySelector('.library')
      const a=menu.getBoundingClientRect()
      const b=document.querySelector('.rollBar').getBoundingClientRect()
      const y=Math.min(a.bottom,b.bottom)-5
      return [y>b.top,menu.contains(document.elementFromPoint(a.left+44,y)),
        menu.contains(document.elementFromPoint(a.left+44,a.bottom-5))]
    })
    console.log(width,overlap)
    assert.deepEqual(overlap,[true,true,true])
    await page.keyboard.press('Escape')
  }
  await page.setViewportSize({width:1280,height:720})
  await page.locator('.openJob').click()
  const input=page.locator('dialog input[type=file]')
  await input.setInputFiles([1,2,3,4].map(i=>({name:i+'.jpg',mimeType:'image/jpeg',buffer:Buffer.from([255,216,255,i])})))
  const pages=page.locator('dialog li')
  await pages.first().dragTo(pages.nth(2))
  assert.deepEqual(await pages.locator('span').allTextContents(),['2.jpg','3.jpg','1.jpg','4.jpg'])
  await input.setInputFiles({name:'Bản nhạc g06.mxl',mimeType:'application/octet-stream',
    buffer:readFileSync('../tmp_out/s3-g06/clean.mxl')})
  await page.evaluate(()=>{
    window.historyLog=[];window.lines=[]
    new MutationObserver(()=>{
      const lines=[...document.querySelectorAll('[role=log] div')].map(x=>x.textContent)
      if(lines.length>window.lines.length) window.lines=lines
      const value=document.querySelector('.jobPanel .jobPercent')?.textContent
      if(value && value!==window.historyLog.at(-1)) window.historyLog.push(value)
    }).observe(document.body,{subtree:true,childList:true,characterData:true})
  })
  await page.locator('.convert').click()
  await page.waitForFunction(()=>window.lines.length===7 || document.querySelector('[role=alert]'))
  console.log(await page.evaluate(()=>[window.lines,window.historyLog,document.querySelector('[role=alert]')?.textContent]))
  assert.equal(await page.evaluate(()=>window.lines.length),7)
  await page.waitForFunction(()=>document.querySelector('.picker span')?.textContent==='Bản nhạc g06.mxl'
    && document.querySelector('.play')?.getAttribute('aria-label')==='Tạm dừng'
    && +document.querySelector('.scrubber input').value>0 && document.querySelector('svg .active'))
  console.log(await page.evaluate(()=>[window.historyLog,document.querySelector('.scrubber input').value,
    document.querySelector('svg .active')?.id]))
  assert.deepEqual(await page.evaluate(()=>window.historyLog),['0%','15%','35%','55%','70%','85%','100%'])
  await page.locator('.openJob').click()
  await page.locator('dialog input[type=file]').setInputFiles({name:'cache.mxl',mimeType:'application/octet-stream',
    buffer:readFileSync('../tmp_out/s3-g06/clean.mxl')})
  await page.getByText(/Đã có trong bộ nhớ đệm/).waitFor()
  const timing=await page.evaluate(()=>performance.getEntriesByType('resource')
    .filter(e=>e.name.includes('/api/jobs/cache-check')).at(-1)?.duration)
  console.log('Cache hit HTTP',timing,'ms')
  assert.ok(timing>=0 && timing<1000)
  assert.deepEqual(errors,[])
} finally {await browser.close()}
