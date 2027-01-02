import assert from 'node:assert/strict'
import {chromium} from 'playwright-core'
import {preview} from 'vite'

const server=await preview({preview:{host:'127.0.0.1',port:4223}})
const browser=await chromium.launch({channel:'chrome'})
try {
  const page=await browser.newPage({viewport:{width:1280,height:780}})
  page.setDefaultTimeout(12000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  let submits=0,deletes=0
  await page.route('**/api/**',r=>{
    const url=new URL(r.request().url())
    if(r.request().method()==='DELETE') {deletes++;return r.fulfill({json:{}})}
    if(url.pathname==='/api/jobs/cache') return r.fulfill({json:{items:[],total_bytes:0}})
    if(url.pathname==='/api/v1/jobs') {
      submits++
      return r.fulfill({json:{job_id:'import'+submits,sse_url:'/events',status_url:'/status',cache_hit:false}})
    }
    if(url.pathname.includes('/artifacts/')) return r.fulfill({path:'public/sandbox/study/'+url.pathname.split('/').at(-1)})
    return r.fulfill({json:{}})
  })
  await page.addInitScript(()=>{
    window.streams=[]
    window.EventSource=class {
      constructor() {window.streams.push(this)}
      close() {this.closed=true}
    }
  })
  const button=name=>page.getByRole('button',{name,exact:true})
  const dialog=page.locator('dialog.jobPanel')
  const pill=page.locator('.openJob')
  const toast=page.locator('.importToast')
  async function send(seq_id,progress,status='running') {
    await page.evaluate(event=>{
      const stream=window.streams.at(-1)
      if(stream.closed) throw Error('Subscription was closed')
      stream.onmessage({data:JSON.stringify({...event,stage:'OMR_RECOGNITION',eta_seconds:56,
        created_at:new Date().toISOString(),message:'Nhận dạng trang '+event.seq_id,
        error:event.status==='failed'?{user_message:'Không đọc được ảnh',user_action:'Chọn lại tệp'}:undefined})})
    },{seq_id,progress,status})
  }
  async function start() {
    await pill.click()
    await dialog.locator('input[type=file]').setInputFiles({name:'Background.musicxml',mimeType:'application/xml',buffer:Buffer.from('<score-partwise/>')})
    await dialog.locator('.convert').click()
    await page.waitForFunction(()=>window.streams.at(-1) && !window.streams.at(-1).closed)
    await send(1,17)
    await dialog.getByText('17%',{exact:true}).waitFor()
  }
  await page.goto(server.resolvedUrls.local[0])
  await page.locator('.paper svg').first().waitFor()
  const original=await page.locator('.picker>button').innerText()
  await start()
  const actions=[()=>button('Chạy ngầm').click(),()=>button('Đóng').click(),
    ()=>page.keyboard.press('Escape'),()=>page.mouse.click(5,5)]
  for(const [i,hide] of actions.entries()) {
    await hide()
    await dialog.waitFor({state:'detached'})
    await pill.getByText((17+i)+'%').waitFor()
    await send(i+2,18+i)
    await pill.getByText((18+i)+'%').waitFor()
    await pill.hover()
    const tip=await page.getByRole('tooltip').innerText()
    assert.match(tip,new RegExp((18+i)+'%.*Nhận dạng trang '+(i+2)+'.*Còn khoảng'))
    await pill.click()
    await dialog.getByText((18+i)+'%',{exact:true}).waitFor()
    assert.equal(await dialog.locator('[role=log] div').count(),i+2)
  }
  assert.equal(await page.evaluate(()=>window.streams.length),1)
  assert.equal(submits,1)
  assert.equal(deletes,0)
  await button('Chạy ngầm').click()
  await dialog.waitFor({state:'detached'})
  await send(6,100,'completed')
  await toast.getByText('Mở ngay').waitFor()
  assert.equal(await pill.getAttribute('data-phase'),'done')
  assert.equal(await page.locator('.picker>button').innerText(),original)
  await button('Mở ngay').click()
  await page.locator('.picker>button',{hasText:'Background.musicxml'}).waitFor()
  await start()
  await page.keyboard.press('Escape')
  await dialog.waitFor({state:'detached'})
  await send(2,40,'failed')
  await button('Xem chi tiết').waitFor()
  assert.equal(await pill.getAttribute('data-phase'),'failed')
  await button('Xem chi tiết').click()
  await dialog.getByRole('alert').getByText('Chọn lại tệp',{exact:true}).waitFor()
  await button('Đóng').click()
  await dialog.waitFor({state:'detached'})
  assert.equal(deletes,0)
  await start()
  await button('Hủy').click()
  await send(2,17,'cancelled')
  await dialog.getByRole('alert').waitFor()
  assert.equal(deletes,1)
  assert.equal(submits,3)
  assert.deepEqual(errors,[])
  console.log('All four minimize paths, one live stream, history, success, failure and explicit cancellation passed')
} finally {await browser.close();await server.close()}
