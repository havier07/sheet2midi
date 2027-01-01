import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
import { preview } from 'vite'

const server=await preview({preview:{host:'127.0.0.1',port:4198}})
const browser=await chromium.launch({channel:'chrome'})
try {
  const page=await browser.newPage()
  page.setDefaultTimeout(15000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.addInitScript(()=>{
    window.motions=[]
    document.addEventListener('animationstart',e=>{
      const el=e.target
      if(!el.matches('.surface')) return
      const shell=el.parentElement
      window.motions.push({name:e.animationName,classes:[...shell.classList],
        animations:el.getAnimations().length,connected:el.isConnected,
        inert:shell.inert,pointer:getComputedStyle(el).pointerEvents,
        open:shell.matches('dialog')?shell.open:true})
    },true)
  })
  await page.route('**/api/jobs/cache',route=>route.fulfill({json:{items:[],total_bytes:0}}))
  await page.route('**/api/health',route=>route.fulfill({json:{}}))
  await page.goto(server.resolvedUrls.local[0])
  await page.locator('.engraving svg').first().waitFor()
  await page.locator('.openJob').hover()
  await page.getByRole('tooltip').waitFor()
  await page.locator('.brand').first().hover()
  await page.locator('.hint').waitFor({state:'detached'})
  const speed=page.locator('.speed>button')
  await speed.click()
  await page.locator('.speedMenu input[type=number]').press('ArrowDown')
  await page.locator('.speedMenu input[type=number]').press('Enter')
  assert.equal(await speed.getAttribute('value'),'0.99')
  await page.getByRole('button',{name:'0.9×',exact:true}).click()
  assert.equal(await speed.getAttribute('value'),'0.9')
  await page.keyboard.press('Escape')
  await page.locator('.speedMenu').waitFor({state:'detached'})
  await page.locator('.tune').click()
  const count=page.locator('.settings').getByLabel('Đếm vào',{exact:true})
  await count.click()
  await page.locator('.choices[data-exit=false]').waitFor()
  await page.keyboard.press('Escape')
  await page.locator('.choices').waitFor({state:'detached'})
  assert.ok(await page.locator('.settings').isVisible())
  await count.click()
  await page.locator('.choices [role=option]').nth(1).click()
  assert.equal(await count.inputValue(),'1')
  await page.locator('.brand').first().click()
  await page.locator('.settings').waitFor({state:'detached'})
  await page.locator('.openJob').click()
  await page.keyboard.press('Escape')
  await page.locator('.jobPanel').waitFor({state:'detached'})
  for(const [trigger,box] of [['.picker button','.library'],['.download','.export'],['.openJob','.jobPanel']]) {
    await page.locator(trigger).first().click()
    await page.locator(box).waitFor()
    await page.locator(box+' > .surface').evaluate(el=>Promise.all(el.getAnimations().map(a=>a.finished)))
    await page.keyboard.press('Escape')
    await page.locator(box).waitFor({state:'detached'})
  }
  const motions=await page.evaluate(()=>window.motions)
  for(const name of ['speedMenu','library','export','settings','choices','jobPanel','hint','status']) {
    for(const phase of ['In','Out']) {
      const expected=(name==='jobPanel'?'modal':'surface')+phase
      const match=motions.find(m=>m.classes.includes(name) && m.name===expected)
      assert.ok(match?.connected && match.open && match.animations>0,JSON.stringify({name,phase,motions}))
      if(phase==='Out') {
        assert.ok(match.inert)
        assert.equal(match.pointer,'none')
      }
    }
  }
  console.log('Real enter + exit animations',motions.length)
  await page.emulateMedia({reducedMotion:'reduce'})
  const mode=page.getByLabel('Hiệu ứng chuyển động')
  for(const [value,reduce,animation] of [
    ['full',true,'surfaceIn'],['auto',true,'fadeIn'],['auto',false,'surfaceIn'],['minimal',false,'fadeIn']
  ]) {
    await page.emulateMedia({reducedMotion:reduce?'reduce':'no-preference'})
    if(value!=='full') {
      await page.locator('.tune').click()
      await mode.selectOption(value)
      await page.locator('.brand').first().click()
      await page.locator('.settings').waitFor({state:'detached'})
    }
    assert.equal(await page.locator('html').getAttribute('data-motion'),value)
    await speed.click()
    await page.waitForFunction(name=>{
      const el=document.querySelector('.speedMenu>.surface')
      if(!el) return false
      const style=getComputedStyle(el)
      return style.animationName===name && +style.opacity>.05 && +style.opacity<.95 &&
        (name==='fadeIn'?style.transform==='none' && style.animationDuration==='0.15s':style.transform!=='none')
    },animation)
    await page.keyboard.press('Escape')
    await page.locator('.speedMenu').waitFor({state:'detached'})
  }
  await page.reload()
  assert.equal(await page.locator('html').getAttribute('data-motion'),'minimal')
  assert.deepEqual(errors,[])
  console.log('All motion modes, OS override, persistence and real opacity passed')
} finally {
  await browser.close()
  await server.close()
}
