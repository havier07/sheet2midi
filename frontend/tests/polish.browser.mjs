import assert from 'node:assert/strict'
import {chromium} from 'playwright-core'
import {preview} from 'vite'

const server=await preview({preview:{host:'127.0.0.1',port:4221}})
const browser=await chromium.launch({channel:'chrome'})
try {
  const page=await browser.newPage({viewport:{width:1350,height:850}})
  page.setDefaultTimeout(20000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  const el=s=>page.locator(s)
  const button=name=>page.getByRole('button',{name,exact:true})
  const label=name=>page.getByLabel(name,{exact:true})
  const press=key=>page.keyboard.press(key)
  const ready=async()=>{
    await el('.engraving svg').first().waitFor()
    await el('.status').waitFor({state:'hidden'})
  }
  await page.route('**/api/jobs/cache',r=>r.fulfill({json:{items:[],total_bytes:0}}))
  await page.addInitScript(()=>{
    window.samples=[]
    window.beats=[]
    window.AudioContext=class extends AudioContext {
      constructor(...args) {super(...args);window.audio=this}
      createOscillator() {
        const oscillator=super.createOscillator()
        const start=oscillator.start.bind(oscillator)
        oscillator.start=t=>{window.beats.push(t);start(t)}
        return oscillator
      }
    }
    window.Worker=class extends Worker {
      postMessage(data,...args) {
        if(data?.ms!==undefined && window.audio) window.samples.push([audio.currentTime,data.ms])
        return super.postMessage(data,...args)
      }
    }
  })
  await page.goto(server.resolvedUrls.local[0])
  await ready()
  async function sections(selector,names) {
    const rows=await el(selector+' .menu-section-label').evaluateAll(nodes=>nodes.map(n=>{
      const css=getComputedStyle(n)
      return [n.innerText,css.fontSize,css.fontWeight,css.textTransform,css.letterSpacing,css.color]
    }))
    assert.deepEqual(rows.map(r=>r[0]),names)
    rows.forEach(([, ...values])=>assert.deepEqual(values,['11px','600','uppercase','0.88px','rgba(148, 163, 184, 0.78)']))
  }
  await el('.download').click()
  await sections('.export',['ÂM THANH & MIDI','BẢN NHẠC','TỪNG BÈ MIDI'])
  await el('.picker>button').click()
  await sections('.library',['BẢN NHẠC MẪU'])
  await el('.brand').click()
  await el('.tune').hover()
  const bounds=await page.getByRole('tooltip').boundingBox()
  assert.ok(bounds.x>=0 && bounds.y>=0 && bounds.x+bounds.width<=1350 && bounds.y+bounds.height<=850)
  await el('.tune').click()
  await sections('.settings',['GIAO DIỆN & TÔNG','PHÁT & LUYỆN TẬP','ÂM THANH','MIXER'])
  assert.equal(await el('[title][data-tooltip],[title] [data-tooltip],[data-tooltip] [title],button[title]').count(),0)
  const mode=label('Hiệu ứng chuyển động')
  assert.deepEqual(await mode.locator('option').evaluateAll(os=>os.map(o=>o.value)),['full','auto','minimal','off'])
  await mode.selectOption('off')
  await page.getByRole('switch',{name:'Máy đếm nhịp'}).click()
  await el('.brand').click()
  assert.equal(await el('.settings').count(),0)
  await press('=')
  await page.waitForFunction(()=>document.querySelector('.pages').style.width==='110%')
  assert.equal(await el('.pages').evaluate(n=>getComputedStyle(n).transform),'none')
  const speed=el('.speed>button')
  const number=el('.speedMenu input[type=number]')
  const slider=el('.speedMenu input[type=range]')
  await speed.click()
  assert.equal(await el('.speedMenu>.surface').evaluate(n=>getComputedStyle(n).animationDuration),'0s')
  const grid=await el('.speedPresets button').evaluateAll(ns=>ns.map(n=>[n.innerText,n.offsetTop]))
  assert.deepEqual(grid.map(g=>g[0]),[.25,.5,.75,.9,1,1.1,1.25,1.5,1.75,2].map(v=>v+'×'))
  assert.equal(new Set(grid.map(g=>g[1])).size,2)
  assert.ok(grid[4][1]<grid[5][1])
  const sample=()=>page.evaluate(()=>{
    const controls=['.speed>button','.speedMenu input[type=number]','.tune','.master']
    return controls.map(s=>{
      const el=document.querySelector(s),r=el.getBoundingClientRect()
      return [r.x,r.width,getComputedStyle(el).fontVariantNumeric]
    })
  })
  const initial=await sample()
  assert.ok(initial.slice(0,2).every(row=>row[2]==='tabular-nums'))
  const rail=await slider.boundingBox()
  await page.mouse.move(rail.x+1,rail.y+8)
  await page.mouse.down()
  for(let i=0;i<=20;i++) {
    await page.mouse.move(rail.x+rail.width*i/20,rail.y+8)
    const value=await number.inputValue()
    assert.match(value,/^\d(\.\d{1,2})?$/)
    assert.equal(await speed.getAttribute('value'),value)
    assert.deepEqual(await sample(),initial)
  }
  await page.mouse.up()
  await button('2×').click()
  assert.equal(await slider.inputValue(),'1500')
  await button('Tăng tốc độ').click()
  assert.equal(await speed.getAttribute('value'),'2.25')
  await button('Giảm tốc độ').click()
  assert.equal(await number.inputValue(),'2')
  for(const rate of [2.5,3,4]) {
    if(rate===4) {
      const r=await slider.boundingBox()
      await page.mouse.move(r.x+r.width/2,r.y+r.height/2)
      await page.mouse.down()
      await page.mouse.move(r.x+r.width-1,r.y+r.height/2,{steps:8})
      await page.mouse.up()
    } else {
      await number.fill(String(rate))
      if(rate===3) await number.blur()
      else await press('Enter')
    }
    assert.equal(await speed.getAttribute('value'),String(rate))
    await press('Escape')
    await page.evaluate(()=>{window.samples=[];window.beats=[]})
    await button('Phát').click()
    await button('Tạm dừng').waitFor()
    await page.waitForTimeout(1150)
    const {samples,beats}=await page.evaluate(()=>({samples,beats}))
    await button('Dừng').click()
    // Fit across many frames because Web Audio only exposes block-aligned timestamps.
    const frames=samples.filter(([t])=>t>samples[0][0]+.22)
    const mean=frames.reduce((sum,[t])=>sum+t,0)/frames.length
    const measured=frames.reduce((sum,[t,m])=>sum+(t-mean)*m,0)/
      (1000*frames.reduce((sum,[t])=>sum+(t-mean)**2,0))
    console.log({rate,measured,clicks:beats.length})
    assert.ok(Math.abs(measured-rate)<.14)
    assert.ok(beats.length>=4)
    const gaps=beats.slice(1).map((b,i)=>(b-beats[i])*rate).sort((a,b)=>a-b)
    assert.ok(gaps[0]>.45,JSON.stringify(gaps))
    assert.ok(Math.abs(gaps[Math.floor(gaps.length/2)]-60/88)<.035,JSON.stringify(gaps))
    await speed.click()
  }
  await number.fill('4')
  await press('Enter')
  await press('Escape')
  await press('[')
  assert.equal(await speed.getAttribute('value'),'3.75')
  await press(']')
  assert.equal(await speed.getAttribute('value'),'4')
  await el('.grip').press('ArrowUp')
  const height=await el('.grip').getAttribute('aria-valuenow')
  await el('.master input').press('End')
  await el('.brand').click()
  await press('m')
  await press('p')
  await el('.tune').click()
  await label('Độ lệch Bluetooth').press('End')
  await label('Đếm vào').selectOption('2')
  await label('Chế độ âm thanh').selectOption('hall')
  await label('Âm vang').selectOption('1')
  for(const name of ['Chia phách','Smart Bass Boost']) await page.getByRole('switch',{name}).click()
  await button('Tăng bán cung').click()
  await label('Ô A').selectOption({value:'2'})
  await page.getByRole('switch',{name:'Lặp A–B'}).click()
  await page.reload()
  await ready()
  assert.equal(await el('html').getAttribute('data-motion'),'off')
  assert.equal(await el('.pages').evaluate(n=>n.style.width),'110%')
  assert.equal(await el('.master input').inputValue(),'0')
  assert.equal(await el('.roll').count(),0)
  assert.equal(await speed.getAttribute('value'),'4')
  await press('m')
  await press('p')
  assert.equal(await el('.master input').inputValue(),'400')
  assert.equal(await el('.grip').getAttribute('aria-valuenow'),height)
  await el('.tune').click()
  for(const [name,v] of [['Độ lệch Bluetooth','250'],['Đếm vào','2'],['Chế độ âm thanh','hall'],['Âm vang','1'],['Ô A','2']])
    assert.equal(await label(name).inputValue(),v,name)
  for(const name of ['Máy đếm nhịp','Chia phách','Smart Bass Boost','Lặp A–B'])
    assert.equal(await page.getByRole('switch',{name}).getAttribute('aria-checked'),'true')
  assert.match(await el('.keyName').innerText(),/\(\+1\)/)
  await button('Chọn bản nhạc').click()
  await el('.libraryList button').filter({hasText:'Sáo'}).click()
  await el('.picker>button').filter({hasText:'Sáo'}).waitFor()
  await el('.tune').click()
  assert.match(await el('.keyName').innerText(),/\(Gốc\)/)
  assert.equal(await label('Ô A').inputValue(),'0')
  assert.equal(await page.getByRole('switch',{name:'Lặp A–B'}).getAttribute('aria-checked'),'false')
  await page.evaluate(()=>{
    localStorage.setItem('sheet2midi.audio',JSON.stringify({volume:-1,speed:90,preset:'bad',metronome:'true'}))
    localStorage.setItem('sheet2midi.zoom','999')
    localStorage.setItem('sheet2midi.motion','bad')
    localStorage.setItem('sheet2midi.song.study','{')
  })
  await page.reload()
  await ready()
  assert.equal(await el('html').getAttribute('data-motion'),'full')
  assert.equal(await el('.pages').evaluate(n=>n.style.width),'160%')
  assert.equal(await el('.master input').inputValue(),'0')
  assert.equal(await speed.getAttribute('value'),'4')
  await el('.tune').click()
  assert.equal(await label('Chế độ âm thanh').inputValue(),'standard')
  assert.equal(await page.getByRole('switch',{name:'Máy đếm nhịp'}).getAttribute('aria-checked'),'false')
  assert.deepEqual(errors,[])
  console.log('Tooltip, motion off, speed grid, audio rates, storage and score isolation passed')
} finally {
  await browser.close()
  await server.close()
}
