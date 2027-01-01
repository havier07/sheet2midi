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
const button=title=>page.getByRole('button',{name:title,exact:true})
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
    const version=await editor.getAttribute('data-version')
    await doEdit()
    await editor.locator('[role=status]',{hasText:'Chưa lưu'}).waitFor()
    assert.equal(await editor.getAttribute('data-version'),version)
    const [response]=await Promise.all([result(),page.keyboard.press('Control+s')])
    const body=await response.json()
    assert.equal(response.status(),200,JSON.stringify(body.detail))
    await page.locator('.hitl[data-version="'+body.score_version+'"]').waitFor()
    await editor.locator('.edit-selected').first().waitFor()
    await editor.locator('[role=status]',{hasText:/Đã lưu/}).waitFor()
    console.log(response.request().postData(),Math.round(response.request().timing().responseEnd),'ms HTTP')
    return body
  }
  await upload('g07.musicxml')
  const changed=await patch(async()=>{
    await page.keyboard.press('ArrowUp')
    await editor.locator('.edit-selected .accid use').waitFor()
    await page.waitForTimeout(300)
    assert.equal(await editor.getAttribute('data-version'),'1')
  })
  assert.equal(changed.sync.events[0].pitch,61)
  assert.match(changed.mei,/accid="s"/)
  await editor.locator('.edit-selected .accid use').waitFor()
  await page.waitForFunction(()=>window.editTime?.sheet && window.editTime.audio,null,{timeout:4000})
  const time=await page.evaluate(()=>window.editTime)
  console.log('ArrowUp to SVG and audio (ms)',time)
  assert.equal(await editor.locator('.durations svg').count(),7)
  assert.equal(await editor.locator('.accidentals button:enabled').count(),3)
  assert.ok(await editor.getByLabel('Chấm dôi').isEnabled())
  const undo=await patch(()=>page.keyboard.press('Control+z'))
  assert.equal(undo.sync.events[0].pitch,60)
  const redo=await patch(()=>page.keyboard.press('Control+Shift+z'))
  assert.equal(redo.sync.events[0].pitch,61)
  const octave=await patch(()=>page.keyboard.press('Shift+ArrowUp'))
  assert.equal(octave.sync.events[0].pitch,73)
  await patch(()=>page.keyboard.press('Shift+ArrowDown'))
  await editor.locator('.edit-selected').waitFor()
  const firstId=await editor.locator('.edit-selected').getAttribute('id')
  await page.keyboard.press('ArrowRight')
  assert.notEqual(await editor.locator('.edit-selected').getAttribute('id'),firstId)
  await page.keyboard.press('ArrowLeft')
  assert.equal(await editor.locator('.edit-selected').getAttribute('id'),firstId)
  await page.keyboard.press('Space')
  await page.waitForFunction(()=>{
    const samples=new Float32Array(window.meter.fftSize)
    window.meter.getFloatTimeDomainData(samples)
    return samples.some(x=>Math.abs(x)>.001)
  })
  assert.ok(await button('Phát').isVisible())
  await editor.getByRole('button',{name:'Sửa lời'}).click()
  const line=await patch(()=>editor.getByLabel('Sửa lời').fill('Đã sửa'))
  assert.equal(line.sync.lyrics[0].text,'Đã sửa')
  await editor.locator('.syl',{hasText:'Đã sửa'}).first().waitFor()
  await editor.locator('g.note .notehead').first().click()
  const half=await patch(()=>page.keyboard.press('4'))
  assert.equal(half.timeline.editor[0].duration_q,'1/2')
  assert.ok(half.timeline.editor[0].rhythm_warning)
  await editor.locator('.issues').waitFor()
  await button('Cảnh báo sau').click()
  assert.equal(await editor.locator('.durations button[aria-pressed=true]').getAttribute('aria-label'),'Đơn')
  const rest=await patch(()=>editor.getByText('+ Lặng',{exact:true}).click())
  assert.ok(rest.timeline.editor[1].rest && !rest.timeline.editor[1].rhythm_warning)
  await patch(()=>page.locator('button[data-tooltip="Xóa sự kiện"]').click())
  const inserted=await patch(()=>editor.getByText('+ Nốt',{exact:true}).click())
  assert.equal(inserted.sync.events.length,5)
  const removed=await patch(()=>page.keyboard.press('Delete'))
  assert.equal(removed.timeline.editor[1].rest,true)
  assert.equal(removed.timeline.editor[1].duration_q,inserted.timeline.editor[1].duration_q)
  const restored=await patch(()=>page.keyboard.press('Control+z'))
  assert.equal(restored.sync.events.length,5)
  // The API toggles a tie from the selected note to its successor.
  await page.keyboard.press('ArrowLeft')
  assert.equal(restored.timeline.editor[0].pitch,restored.timeline.editor[1].pitch)
  const tied=await patch(()=>page.keyboard.press('t'))
  assert.equal(tied.sync.events.length,4)
  assert.ok(tied.sync.events.some(e=>e.tied_visual_segments.length===2))
  await button('Sửa bản nhạc').click()
  await button('Phát').click()
  await page.waitForFunction(()=>document.querySelector('meter').value>.001)
  await button('Tạm dừng').click()
  if(process.env.S5A_OMR==='1') {
    await upload('steps.png')
    await editor.locator('.sourceBox').waitFor()
    if(process.env.HITL_SCREENSHOT) await page.screenshot({path:process.env.HITL_SCREENSHOT})
    await editor.locator('g.note .notehead').last().click()
    await patch(()=>page.keyboard.press('4'))
    await editor.locator('.rhythm-warning .staff>path').first().click({force:true})
    await page.waitForFunction(()=>{
      const view=document.querySelector('.sourceScroll')
      const box=document.querySelector('.sourceBox').getBoundingClientRect()
      return view.querySelector(".sourcePage").getBoundingClientRect().left<view.getBoundingClientRect().left && box.right<=view.getBoundingClientRect().right+1
    })
    assert.ok(await editor.locator('.sourceBox').evaluate(el=>{
      const b=el.getBoundingClientRect(), v=el.closest('.sourceScroll').getBoundingClientRect()
      return b.left>=v.left-1 && b.right<=v.right+1 && b.width>0 && b.height>0
    }))
    await editor.getByRole('switch',{name:'Lớp phủ đối chiếu'}).click()
    assert.equal(await editor.locator('.sourceBox').count(),0)
    await editor.getByRole('switch',{name:'Lớp phủ đối chiếu'}).click()
    await button('Phóng to ảnh').click()
    const splitter=editor.getByRole('separator')
    await splitter.press('ArrowRight')
    assert.equal(await splitter.getAttribute('aria-valuenow'),'48')
    await editor.getByRole('button',{name:'Sửa lời'}).click()
    const marked=await patch(()=>editor.getByLabel('Sửa lời').fill('L�i'))
    assert.ok(marked.sync.warnings.some(w=>w.startsWith('text_warning:')))
    await editor.locator('g.note .notehead').first().click()
    await page.waitForFunction(()=>{
      const box=document.querySelector('.sourceBox')
      const view=box.closest('.sourceScroll')
      const region=box.getBoundingClientRect()
      const center=region.left+region.width/2
      return parseFloat(box.style.left)<30 &&
        Math.abs(center-view.getBoundingClientRect().left-view.clientWidth/2)<2
    })
    const firstScroll=await editor.locator('.sourcePage').evaluate(el=>el.getBoundingClientRect().left)
    await editor.locator('.text-warning tspan').last().click()
    await page.waitForFunction(first=>{
      const box=document.querySelector('.sourceBox')
      const view=box.closest('.sourceScroll')
      const region=box.getBoundingClientRect()
      const center=region.left+region.width/2
      return parseFloat(box.style.left)>70 && view.querySelector(".sourcePage").getBoundingClientRect().left<first-view.clientWidth &&
        Math.abs(center-view.getBoundingClientRect().left-view.clientWidth/2)<2
    },firstScroll)
    assert.equal(await editor.getByLabel('Sửa lời').inputValue(),'L�i')
    assert.ok(await editor.getByLabel('Sửa lời').evaluate(el=>document.activeElement===el))
    console.log('OMR preview, rhythm and lyric warning zoom OK')
  }
  // Use the sandbox's real 160-measure MEI and worker pagination for distant jumps.
  const dir='public/sandbox/long/'
  const timeline=JSON.parse(readFileSync(dir+'timeline.json'))
  const sync=JSON.parse(readFileSync(dir+'sync_map.json'))
  const measures=[...readFileSync(dir+'output.mei','utf8').matchAll(/<measure xml:id="([^"]+)" n="(\d+)"/g)]
  timeline.editor=measures.map(([,id,number],index)=>{
    const event=sync.events.find(e=>e.start_tick===timeline.bars[index].tick)
    return {note_id:event.musicxml_note_id,mei_xml_id:event.mei_xml_id,measure:number,measure_id:id,
      voice:'1',staff:'1',pitch:event.pitch,rest:false,grace:false,duration_q:'1',lyrics:[],
      rhythm_warning:['33','134'].includes(number)}
  })
  await page.route('**/api/v1/jobs/*/artifacts/*',route=>{
    const file=route.request().url().split('/').at(-1)
    return route.fulfill(file==='timeline.json'?{json:timeline}:{path:dir+file})
  })
  await upload('g06.musicxml')
  for(const [action,number] of [['sau',33],['sau',134],['trước',33]]) {
    await button('Cảnh báo '+action).click()
    await page.waitForFunction(id=>{
      const note=document.querySelector('.edit-selected')
      if(!note || note.closest('.measure')?.id!==id) return false
      const head=note.querySelector('.notehead').getBoundingClientRect()
      const view=note.closest('.viewport').getBoundingClientRect()
      return Math.abs(head.y+head.height/2-view.y-view.height/2)<4
    },timeline.editor[number-1].measure_id)
    await page.waitForTimeout(250)
    assert.equal(await editor.locator('.edit-selected').getAttribute('id'),timeline.editor[number-1].mei_xml_id)
  }
  console.log('Cross-page warning navigation 33 → 134 → 33 centered')
  assert.deepEqual(errors,[])
  assert.ok(Math.max(time.sheet,time.audio)<500,JSON.stringify(time))
} catch(error) {
  console.log('Source geometry',await page.evaluate(()=>{
    const box=document.querySelector('.sourceBox'),view=box?.closest('.sourceScroll')
    return [box?.style.left,view?.scrollLeft,view?.clientWidth]
  }))
  console.log(errors,await page.locator('body').innerText().catch(()=>''))
  throw error
} finally {await browser.close()}
