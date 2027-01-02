// All destructive requests are intercepted. Production builds never contact a user's cache here.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { chromium } from 'playwright-core'
import { preview } from 'vite'

const server=await preview({preview:{host:'127.0.0.1',port:4218}})
const browser=await chromium.launch({channel:'chrome'})
const page=await browser.newPage({viewport:{width:1350,height:850}})
const errors=[]
page.on('pageerror',e=>errors.push(e.message))
page.setDefaultTimeout(18000)
const button=title=>page.getByRole('button',{name:title,exact:true})
const text=name=>page.getByRole('button',{name,exact:true})
const menu=()=>button('Chọn bản nhạc').click()
const manager=async()=>{await menu();await page.locator('.manage').click();await page.locator('.cacheManager').waitFor()}
const confirm=async()=>{await text('Xác nhận xóa').click();await page.locator('.cacheConfirm').waitFor({state:'detached'})}
let items=['D studio','Bm MIDI','Old','Other'].map((title,i)=>({
  job_id:'score'+i,title,filename:title+'.'+['pdf','mid','mxl','mei'][i],
  source_type:['OMR','MIDI','MusicXML','MEI'][i],version:i===0?2:1,page_count:i===0?2:null,
  disk_bytes:(4-i)*1024**2,is_stale:i===2,created_at:'2026-01-04'
}))
await page.route('**/api/**',route=>{
  const req=route.request(),url=new URL(req.url()),parts=url.pathname.split('/')
  if(parts[2]==='jobs') {
    if(req.method()==='PATCH') {
      const score=items.find(s=>s.job_id===parts[3])
      score.renamed=true
      score.title=req.postDataJSON().title
      return route.fulfill({json:score})
    }
    if(req.method()==='DELETE') {
      const scope=url.searchParams.get('scope')
      const job_ids=items.filter(s=>scope==='all'||(scope==='stale'?s.is_stale:s.job_id===parts[3])).map(s=>s.job_id)
      items=items.filter(s=>!job_ids.includes(s.job_id))
      return route.fulfill({json:{job_ids}})
    }
    return route.fulfill({json:{items,total_bytes:items.reduce((a,b)=>a+b.disk_bytes,0)}})
  }
  const file=parts.at(-1),dir='public/sandbox/study/'
  if(file==='preview.png') return route.fulfill({path:'../tests/omr/steps.png'})
  if(file==='timeline.json'||file==='sync_map.json') {
    const data=JSON.parse(readFileSync(dir+file))
    const minor=parts[4]==='score1'
    if(data.events) {
      const seq=minor?[59,62,66,64,67,66,70,59]:[62,66,69,67,71,69,73,62]
      data.events.forEach((e,i)=>{e.pitch=seq[i%8]})
      data.events.at(-1).pitch=seq[0]
    } else {
      if(!minor) data.key={fifths:2}
      const n=JSON.parse(readFileSync(dir+'sync_map.json')).events[0]
      data.editor=[{note_id:n.musicxml_note_id,mei_xml_id:n.mei_xml_id,measure:'1',measure_id:'first',
        staff:'1',voice:'1',pitch:62,rest:false,grace:false,duration_q:'1',lyrics:[],
        source:{preview:'preview.png',source_bbox:[.32,.35,.51,.52]}}]
    }
    return route.fulfill({json:data})
  }
  return route.fulfill({path:dir+file})
})
await page.addInitScript(()=>{
  window.Worker=class extends Worker {
    postMessage(data,...args) {
      if(data?.ms!==undefined) {window.lastFrame=data.ms;window.left=data.left}
      if(data?.view) window.pan=data.view.pan
      return super.postMessage(data,...args)
    }
  }
})
try {
  await page.goto(server.resolvedUrls.local[0])
  await page.locator('.engraving svg').first().waitFor()
  await page.locator('.status').waitFor({state:'hidden'})
  const dy=await page.evaluate(async()=>{
    const el=document.querySelector('.viewport'), r=el.getBoundingClientRect()
    const m=document.querySelector('.active')?.closest('.measure')??el.querySelector('.measure')
    const y=()=>m.getBoundingClientRect().top+m.getBoundingClientRect().height/2
    const initial=y(),scales=[]
    if(initial<r.top||initial>r.bottom) throw Error('first measure not visible')
    for(let i=0;i<4;i++) {
      document.querySelectorAll('.zoom button')[2].click()
      await new Promise(requestAnimationFrame)
      scales.push(new DOMMatrix(getComputedStyle(el.querySelector('.pages')).transform).a)
    }
    const pages=el.querySelector('.pages')
    if(!pages.style.transform.includes('scale')) throw Error('missing preview')
    await new Promise(r=>setTimeout(r,360))
    if(!scales.some(k=>k>1 && k<1.4) || scales.some((k,i)=>i && k<scales[i-1])) throw Error('zoom tween '+scales)
    if(pages.style.transform||pages.style.width!=='140%') throw Error('missing commit')
    return Math.abs(initial-y())
  })
  console.log('Sheet zoom center drift (px)',dy)
  assert.ok(dy<1)
  await button('Khôi phục 100%').click()
  for(const space of [false,true]) {
    await button('Phát').click()
    await button('Tạm dừng').waitFor()
    await page.waitForTimeout(750)
    const delta=await page.evaluate(async space=>{
      const at=window.lastFrame
      if(space) {
        document.activeElement.blur()
        window.dispatchEvent(new KeyboardEvent('keydown',{key:' ',code:'Space',bubbles:true}))
      } else document.querySelector('.play').click()
      await new Promise(r=>setTimeout(r,200))
      return [at,window.lastFrame-at]
    },space)
    console.log('Pause frame and delta (ms)',delta)
    assert.ok(delta[0]>0)
    assert.equal(delta[1],0)
    await button('Phát').waitFor()
  }
  await menu()
  await page.locator('.library input').fill('Bm')
  await page.locator('.quickScore button').first().click()
  await page.locator('.tune').click()
  assert.equal(await page.locator('.keyName').innerText(),'Bm (Gốc)')
  const select=page.locator('.settings select').first()
  await select.click()
  assert.ok(await select.evaluate(el=>[...document.querySelectorAll('select')].every(s=>{
    const css=getComputedStyle(s)
    return css.appearance==='none' && css.backgroundImage.includes('svg') && css.backgroundColor==='rgb(35, 53, 78)'
  })))
  await page.keyboard.press('Escape')
  await page.locator('.brand').click()
  await manager()
  const panel=page.locator('.cacheManager')
  await panel.locator('select').click()
  await panel.getByRole('listbox').getByRole('option',{name:'Tên A–Z'}).click()
  await text('OMR').click()
  assert.equal(await panel.locator('.savedScore').count(),1)
  await panel.getByRole('button',{name:'Đổi tên',exact:true}).click()
  await panel.getByLabel('Tên bản nhạc').fill('Bản mới')
  await text('Lưu').click()
  await panel.getByText('Bản mới',{exact:true}).waitFor()
  await text('Mở').click()
  await button('Sửa bản nhạc').waitFor()
  await page.locator('.rollCanvas').hover()
  await page.mouse.wheel(0,120)
  await page.waitForFunction(()=>window.pan!==0 && Number.isFinite(window.pan))
  await page.locator('.tune').click()
  const key=page.locator('.keyName')
  assert.equal(await key.innerText(),'D (Gốc)')
  await key.click()
  const wheelArea=page.locator('.keyWheel')
  const amber='rgb(251, 191, 36)'
  assert.equal(await key.evaluate(el=>getComputedStyle(el).color),amber)
  assert.equal(await page.locator('#keyCenter').evaluate(el=>getComputedStyle(el).color),amber)
  const lock=await wheelArea.evaluate(async el=>{
    const snapshot=()=>[window.scrollY,document.querySelector('.settings>.surface').scrollTop,
      document.querySelector('.viewport').scrollTop,window.pan,window.left]
    const before=snapshot()
    const wheel=target=>target.dispatchEvent(new WheelEvent('wheel',{deltaY:100,cancelable:true,bubbles:true}))
    for(const target of [el.closest('.keyMenu'),el.closest('.keyMenu').querySelector('button'),
      document.querySelector('.settings'),document.querySelector('.rollCanvas')]) {
      if(wheel(target)) throw Error('Unblocked wheel '+target.className)
    }
    const leaks=[]
    for(const type of ['wheel','touchmove']) document.addEventListener(type,()=>leaks.push(type),{once:true})
    const cancelled=[new WheelEvent('wheel',{deltaY:100,cancelable:true,bubbles:true}),
      new Event('touchmove',{cancelable:true,bubbles:true})].map(e=>!el.dispatchEvent(e))
    await new Promise(r=>setTimeout(r,280))
    return {before,after:snapshot(),cancelled,leaks}
  })
  assert.deepEqual(lock.before,lock.after)
  assert.deepEqual(lock.cancelled,[true,true])
  assert.deepEqual(lock.leaks,[])
  assert.equal(await wheelArea.locator('[data-original=true]').innerText(),'D (Gốc)')
  await page.keyboard.press('ArrowUp')
  for(let i=0;i<14;i++) await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  assert.equal(await key.innerText(),'E (+2)')
  await page.locator('.keyMenu').waitFor({state:'detached'})
  await button('Tăng bán cung').click()
  assert.equal(await key.innerText(),'F (+3)')
  for(let i=0;i<9;i++) await button('Tăng bán cung').click()
  assert.equal(await key.innerText(),'D (+12)')
  await key.click()
  assert.equal(await page.locator('#keyCenter').innerText(),'D (+12)')
  await page.locator('.keyWheel').hover()
  await page.mouse.wheel(0,-100)
  await page.waitForFunction(()=>document.querySelector('.keyName').innerText.includes('(-1)'))
  const wheel=await page.locator('.keyWheel').boundingBox()
  await page.mouse.move(wheel.x+50,wheel.y+110)
  await page.mouse.down()
  await page.mouse.move(wheel.x+50,wheel.y+42,{steps:5})
  await page.mouse.up()
  await page.waitForTimeout(480)
  assert.ok(!(await key.innerText()).includes('(-1)'))
  await text('Về gốc').click()
  for(let i=0;i<12;i++) await button('Giảm bán cung').click()
  assert.equal(await key.innerText(),'D (-12)')
  await page.locator('.brand').click()
  await button('Sửa bản nhạc').click()
  await page.locator('.sourceBox').waitFor()
  await page.waitForFunction(()=>document.querySelector('.sourcePage img')?.naturalHeight>0)
  const err=await page.evaluate(async()=>{
    const el=document.querySelector('.sourcePage'),box=el.querySelector('.sourceBox')
    const center=()=>{const r=box.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}
    const [x,y]=center(),w=el.offsetWidth
    let err=0,lastWidth=w,steps=0
    for(let i=0;i<32;i++) {
      if(i<5) document.querySelectorAll('.sourceTools button')[1].click()
      await new Promise(requestAnimationFrame)
      const width=el.getBoundingClientRect().width
      if(width<lastWidth-.01) throw Error('source zoom reversed')
      if(width>lastWidth+.01) steps++
      lastWidth=width
      const [a,b]=center()
      err=Math.max(err,Math.abs(a-x),Math.abs(b-y),Math.abs(el.offsetWidth-w))
    }
    if(steps<3) throw Error('missing interpolation')
    return err
  })
  console.log('Source zoom max drift (px)',err)
  assert.ok(err<1)
  const cursor=await page.evaluate(async()=>{
    const el=document.querySelector('.sourcePage'),view=el.parentElement
    const v=view.getBoundingClientRect()
    const clientX=Math.round(v.x+v.width*.45),clientY=Math.round(v.y+v.height*.65)
    const before=el.getBoundingClientRect()
    view.dispatchEvent(new WheelEvent('wheel',{ctrlKey:true,clientX,clientY,deltaY:120,cancelable:true}))
    await new Promise(r=>setTimeout(r,450))
    const after=el.getBoundingClientRect()
    return [before.width-after.width,Math.abs((clientX-before.x)*after.width/before.width+after.x-clientX),
      Math.abs((clientY-before.y)*after.height/before.height+after.y-clientY)]
  })
  console.log('Ctrl+wheel shrink and cursor drift (px)',cursor)
  assert.ok(cursor[0]>0 && cursor[1]<1 && cursor[2]<1)
  await page.locator('.splitter').press('ArrowRight')
  const ratio=await page.locator('.splitter').getAttribute('aria-valuenow')
  assert.equal(ratio,'48')
  await button('Sửa bản nhạc').click()
  await page.reload()
  await manager()
  await panel.locator('.savedScore').filter({hasText:'Bản mới'}).getByRole('button',{name:'Mở'}).click()
  await button('Sửa bản nhạc').click()
  assert.equal(await page.locator('.splitter').getAttribute('aria-valuenow'),ratio)
  await button('Sửa bản nhạc').click()
  await manager()
  await text('Dọn bản cũ').click()
  await confirm()
  assert.equal(items.length,3)
  await panel.getByRole('checkbox',{name:'Chọn Other'}).click()
  await panel.getByRole('checkbox',{name:'Chọn Bản mới'}).click()
  await text('Xóa đã chọn (2)').click()
  await confirm()
  await page.locator('.picker>button span',{hasText:'Bm MIDI'}).waitFor()
  await manager()
  await text('Xóa toàn bộ bộ đệm').click()
  await confirm()
  await page.locator('.emptyLibrary .openJob').waitFor()
  assert.equal(items.length,0)
  assert.deepEqual(errors,[])
  console.log('Wheel, dropdown, cache manager and fallback OK')
} catch(e) {
  console.log(errors, (await page.locator('body').innerText()).slice(0,700))
  throw e
} finally {await browser.close();await server.close()}
