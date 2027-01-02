// Run after a production build against the local API and static frontend.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {chromium} from 'playwright-core'

const url=process.env.S4C_URL??'http://localhost:5173'
const key=process.env.S4C_KEY??''
const browser=await chromium.launch({channel:'chrome',headless:true})
try {
  const context=await browser.newContext({viewport:{width:1280,height:780},
    permissions:['clipboard-read','clipboard-write']})
  const page=await context.newPage()
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('console',msg=>{if(msg.type()==='error' && !msg.text().includes('Failed to load resource')) errors.push(msg.text())})
  page.setDefaultTimeout(30000)
  await page.goto(url)
  await page.locator('.grip').waitFor()
  await page.locator('.openJob').click()
  const dialog=page.locator('.jobPanel')
  const file=dialog.locator('input[type=file]')
  await dialog.locator('.advanced summary').click()
  await dialog.locator('input[type=password]').fill(key)
  await file.setInputFiles({name:'Bản nhạc số 1.musicxml',mimeType:'application/xml',
    buffer:readFileSync('../tests/golden/g06.musicxml')})
  await dialog.locator('.convert').click()
  await page.getByText('Bản nhạc số 1.musicxml',{exact:true}).last().waitFor()
  await page.locator('.picker span',{hasText:'Bản nhạc số 1.musicxml'}).waitFor()
  await page.locator('.paper svg').first().waitFor()
  async function menu() {
    const trigger=page.locator('.download')
    if(await trigger.getAttribute('aria-expanded')!=='true') await trigger.click()
    await page.locator('.export[data-exit=false] > .surface').waitFor()
  }
  await menu()
  assert.equal(await page.locator('.export').getByText(/mscz/).count(),0)
  const cases=[['MIDI · Expressive','_expressive.mid','MThd'],['MIDI · Quantized','.mid','MThd'],
    ['MusicXML nén','.mxl','PK'],['MusicXML ·','.musicxml','<score-partwise'],['MEI ·','.mei','<mei'],
    ['SVG ·','.svg','<svg']]
  for(const [text,extension,mark] of cases) {
    await menu()
    const [download]=await Promise.all([page.waitForEvent('download'),
      page.locator('.export').getByText(text,{exact:false}).click()])
    const name=download.suggestedFilename()
    assert.equal(name,'Bản nhạc số 1'+extension)
    const bytes=readFileSync(await download.path())
    assert.ok(bytes.includes(Buffer.from(mark)))
    console.log(name,bytes.length)
  }
  await page.setViewportSize({width:390,height:690})
  await menu()
  const popup=await page.locator('.export').boundingBox()
  assert.ok(popup.x>=0 && popup.x+popup.width<=390 && popup.y+popup.height<=690)
  await page.keyboard.press('Escape')
  await page.locator('.openJob').click()
  const stamp=Date.now()
  const event={job_id:'demo',seq_id:1,status:'running',stage:'OMR_RECOGNITION',progress:45,
    message:'Nhận dạng trang 2/3 (Audiveris)',created_at:new Date(stamp).toISOString(),
    total_estimated_seconds:100,eta_seconds:55,elapsed_seconds:45,
    stage_estimates:[
      {stage:'preprocess_cv',label:'Sơ xử lý ảnh',estimated_seconds:2,elapsed_seconds:3,status:'completed'},
      {stage:'omr_recognition',label:'Nhận dạng trang 1/3 (Audiveris)',estimated_seconds:25,elapsed_seconds:35,status:'completed'},
      {stage:'omr_recognition',label:'Nhận dạng trang 2/3 (Audiveris)',estimated_seconds:35,elapsed_seconds:7,status:'running'},
      {stage:'omr_recognition',label:'Nhận dạng trang 3/3 (HOMR)',estimated_seconds:15,elapsed_seconds:0,status:'pending'},
      {stage:'ocr_fusion',label:'Ghép lời và nhãn',estimated_seconds:4,elapsed_seconds:0,status:'pending'},
      {stage:'compile_mei',label:'Biên dịch MIDI và MEI',estimated_seconds:2,elapsed_seconds:0,status:'pending'}]}
  const error={code:'E311',subcode:'E311_OMR_TIMEOUT',stage:'omr_recognition',
    user_message:'Bộ nhận dạng đã vượt thời gian chờ.',user_action:'Thử tách trang phức tạp.',
    technical_detail:'Audiveris timed out after 180s',context:{page:2,engine:'Audiveris',timeout_seconds:180}}
  let attempt=0
  // A second tab joining an active job must still see the live estimates.
  await page.route('**/api/v1/jobs',route=>route.fulfill({json:{job_id:'demo',sse_url:'/demo-events',status_url:'/status',cache_hit:true,status:'running'}}))
  await page.route('**/demo-events*',async route=>{
    attempt++
    if(attempt>1) {
      assert.equal(new URL(route.request().url()).searchParams.get('after_id'),'1')
      await new Promise(resolve=>setTimeout(resolve,3500))
    }
    const value=attempt===1?event:{...event,seq_id:2,status:'failed',stage:'FAILED',error,
      stage_estimates:event.stage_estimates.map(row=>row.status==='running'?{...row,status:'failed'}:row)}
    return route.fulfill({contentType:'text/event-stream',body:'data: '+JSON.stringify(value)+'\n\n'})
  })
  await file.setInputFiles({name:'Bài kiểm tra.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-')})
  await dialog.locator('.convert').click()
  await dialog.locator('.jobTotals').waitFor()
  assert.deepEqual(await dialog.locator('[data-status=completed] .timeBadge').allTextContents(),['3s','35s'])
  // 38 s spent on 27 s planned. After the first EMA update the 15 s page
  // takes 16.925 s, rounded up in the UI.
  assert.equal(await dialog.locator('[data-status=pending] .timeBadge').first().innerText(),'khoảng 17s')
  const remaining=dialog.locator('.jobTotals strong').last()
  const initial=await remaining.textContent()
  assert.match(initial,/^khoảng \d+s$/)
  assert.doesNotMatch(await dialog.locator('.jobTiming').textContent(),/~|[-−]\d/)
  await page.waitForFunction(text=>document.querySelector('.jobTotals span:last-child strong')?.textContent!==text,initial)
  assert.match(await dialog.locator('.jobPhases [data-status=running]').textContent(),/2\/3.*Audiveris.*Còn/)
  assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth))
  await dialog.locator('.diagnostic summary').waitFor()
  assert.match(await dialog.getByRole('alert').textContent(),/Thử tách trang/)
  await dialog.locator('.diagnostic summary').click()
  await dialog.getByText('Copy',{exact:true}).click()
  assert.deepEqual(JSON.parse(await page.evaluate(()=>navigator.clipboard.readText())),error)
  await page.unroute('**/demo-events*')
  await page.route('**/demo-events*',route=>{
    const overdue={...event,elapsed_seconds:107,eta_seconds:0,created_at:new Date().toISOString(),
      stage_estimates:event.stage_estimates.map(s=>s.status==='running'?{...s,elapsed_seconds:42}:s)}
    return route.fulfill({contentType:'text/event-stream',body:'data: '+JSON.stringify(overdue)+'\n\n'})
  })
  await dialog.locator('.convert').click()
  await dialog.locator('.jobPhases [data-status=running]').getByText(/vượt dự kiến/).waitFor()
  assert.doesNotMatch(await dialog.locator('.jobTiming').textContent(),/đang hoàn tất/)
  assert.match(await remaining.textContent(),/^khoảng 28s$/)
  assert.deepEqual(await dialog.locator('[data-status=pending] .timeBadge').allTextContents(),
    ['khoảng 17s','khoảng 5s','khoảng 3s'])
  assert.deepEqual(errors,[])
  console.log('Mobile menu, ETA countdown, E311 and clipboard OK')
} finally {await browser.close()}
