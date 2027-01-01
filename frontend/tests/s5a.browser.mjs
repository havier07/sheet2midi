// Run with a production build served next to an isolated local API.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {chromium} from 'playwright-core'

const url=process.env.S5A_URL??'http://127.0.0.1:8185'
const browser=await chromium.launch({channel:'chrome',headless:true})
const page=await browser.newPage({viewport:{width:1350,height:840}})
const errors=[]
page.on('pageerror',e=>errors.push(e.message))
page.on('response',r=>{if(r.status()>=400) console.log(r.status(),r.url())})
page.setDefaultTimeout(15000)
const editor=page.locator('.hitl')
const button=title=>page.getByTitle(title,{exact:true})
const result=()=>page.waitForResponse(r=>r.request().method()==='PATCH')
try {
  await page.addInitScript(()=>{
    const create=AudioContext.prototype.createAnalyser
    AudioContext.prototype.createAnalyser=function(){return window.meter=create.call(this)}
    window.addEventListener('keydown',e=>{
      if(e.key!=='ArrowUp' || !window.meter) return
      const start=performance.now()
      const old=document.querySelector('.edit-selected')
      const samples=new Float32Array(window.meter.fftSize)
      const time=window.editTime={}
      function tick(){
        const elapsed=performance.now()-start
        const fresh=document.querySelector('.edit-selected')
        if(!time.sheet && fresh && fresh!==old && fresh.querySelector('.accid use')) time.sheet=elapsed
        window.meter.getFloatTimeDomainData(samples)
        if(!time.audio && samples.some(s=>Math.abs(s)>.001)) time.audio=elapsed
        if((!time.sheet || !time.audio) && elapsed<3000) requestAnimationFrame(tick)
      }
      requestAnimationFrame(tick)
    },true)
  })
  await page.goto(url)
  async function upload(name) {
    await page.locator('.openJob').click()
    const dialog=page.locator('.jobPanel')
    await dialog.locator('.advanced summary').click()
    await dialog.locator('input[type=password]').fill(process.env.S5A_KEY??'')
    await dialog.locator('input[type=file]').setInputFiles({name,mimeType:name.endsWith('png')?'image/png':'application/xml',
      buffer:readFileSync('../tests/'+(name.endsWith('png')?'omr/':'golden/')+name)})
    await dialog.locator('.convert').click()
    await page.locator('.picker span',{hasText:name}).waitFor({timeout:200000})
    await button('Tạm dừng').waitFor()
    await button('Sửa bản nhạc').click()
    await editor.locator('g.note').first().waitFor()
    await editor.locator('g.note .notehead').first().click()
    await page.waitForFunction(()=>{
      if(!window.meter) return false
      const s=new Float32Array(window.meter.fftSize)
      window.meter.getFloatTimeDomainData(s)
      return s.every(x=>Math.abs(x)<.0001)
    })
  }
  async function patch(doEdit) {
    const [response]=await Promise.all([result(),doEdit()])
    const body=await response.json()
    assert.equal(response.status(),200,JSON.stringify(body.detail))
    await page.locator('.hitl[data-version="'+body.score_version+'"]').waitFor()
    await editor.locator('.edit-selected').first().waitFor()
    console.log(response.request().postData(),Math.round(response.request().timing().responseEnd),'ms HTTP')
    return body
  }
  await upload('g07.musicxml')
  const changed=await patch(()=>page.keyboard.press('ArrowUp'))
  assert.equal(changed.sync.events[0].pitch,61)
  assert.match(changed.mei,/accid="s"/)
  await editor.locator('.edit-selected .accid use').waitFor()
  await page.waitForFunction(()=>window.editTime?.sheet && window.editTime.audio,null,{timeout:4000})
  const time=await page.evaluate(()=>window.editTime)
  console.log('ArrowUp to SVG and audio (ms)',time)
  const line=await patch(()=>editor.getByLabel('Sửa lời').fill('Đã sửa'))
  assert.equal(line.sync.lyrics[0].text,'Đã sửa')
  await editor.locator('.syl',{hasText:'Đã sửa'}).first().waitFor()
  await editor.locator('g.note .notehead').first().click()
  const half=await patch(()=>page.keyboard.press('4'))
  assert.equal(half.timeline.editor[0].duration_q,'1/2')
  assert.ok(half.timeline.editor[0].rhythm_warning)
  await editor.getByLabel('Trường độ chèn').selectOption('1/2')
  const rest=await patch(()=>editor.getByText('+ Lặng',{exact:true}).click())
  assert.ok(rest.timeline.editor[1].rest && !rest.timeline.editor[1].rhythm_warning)
  await patch(()=>button('Xóa sự kiện').click())
  const inserted=await patch(()=>editor.getByText('+ Nốt',{exact:true}).click())
  assert.equal(inserted.sync.events.length,5)
  const tied=await patch(()=>editor.getByText('Nối nốt',{exact:true}).click())
  assert.equal(tied.sync.events.length,4)
  assert.ok(tied.sync.events.some(e=>e.tied_visual_segments.length===2))
  await button('Sửa bản nhạc').click()
  await button('Phát').click()
  await page.waitForFunction(()=>document.querySelector('meter').value>.001)
  await button('Tạm dừng').click()
  if(process.env.S5A_OMR==='1') {
    await upload('steps.png')
    await editor.locator('.sourceBox').waitFor()
    await editor.locator('g.note .notehead').last().click()
    await patch(()=>page.keyboard.press('4'))
    await editor.locator('.rhythm-warning .staff>path').first().click({force:true})
    await page.waitForFunction(()=>document.querySelector('.sourceScroll').scrollLeft>0)
    assert.ok(await editor.locator('.sourceBox').evaluate(el=>{
      const b=el.getBoundingClientRect(), v=el.closest('.sourceScroll').getBoundingClientRect()
      return b.left>=v.left-1 && b.right<=v.right+1 && b.width>0 && b.height>0
    }))
    const marked=await patch(()=>editor.getByLabel('Sửa lời').fill('L�i'))
    assert.ok(marked.sync.warnings.some(w=>w.startsWith('text_warning:')))
    await editor.locator('g.note .notehead').first().click()
    await page.waitForFunction(()=>parseFloat(document.querySelector('.sourceBox').style.left)<30)
    const firstScroll=await editor.locator('.sourceScroll').evaluate(el=>el.scrollLeft)
    await editor.locator('.text-warning tspan').last().click()
    await page.waitForFunction(first=>parseFloat(document.querySelector('.sourceBox').style.left)>70 &&
      document.querySelector('.sourceScroll').scrollLeft>first+document.querySelector('.sourceScroll').clientWidth,firstScroll)
    assert.equal(await editor.getByLabel('Sửa lời').inputValue(),'L�i')
    assert.ok(await editor.getByLabel('Sửa lời').evaluate(el=>document.activeElement===el))
    console.log('OMR preview, rhythm and lyric warning zoom OK')
  }
  assert.deepEqual(errors,[])
  assert.ok(Math.max(time.sheet,time.audio)<500,JSON.stringify(time))
} catch(error) {
  console.log(errors,await page.locator('body').innerText().catch(()=>''))
  throw error
} finally {await browser.close()}
