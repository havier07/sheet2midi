// Exercise a multi-page A4 print in Chrome using the built-in long study.
import assert from 'node:assert/strict'
import { preview } from 'vite'
import { chromium } from 'playwright-core'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const server=await preview({preview:{host:'127.0.0.1',port:4187}})
const browser=await chromium.launch({channel:'chrome',headless:true})
try {
  const page=await browser.newPage({viewport:{width:1280,height:780}})
  const errors=[]
  page.on('pageerror',err=>errors.push(err.message))
  // Capture the real print request, then use Chrome's PDF target instead
  // of racing its platform print dialog with another print job.
  await page.addInitScript(()=>{
    const open=window.open.bind(window)
    window.open=(...args)=>{
      const child=open(...args)
      if(child) child.print=()=>{child.document.body.dataset.print='ready'}
      return child
    }
  })
  const assets=process.env.SCORE_ARTIFACTS
  if(assets) await page.route('**/sandbox/long/*',route=>{
    const name=new URL(route.request().url()).pathname.split('/').at(-1)
    return route.fulfill({body:readFileSync(join(assets,name))})
  })
  await page.goto(server.resolvedUrls.local[0])
  const json=JSON.parse(await page.locator('script[type="application/ld+json"]').textContent())
  assert.equal(json['@type'],'WebApplication')
  await page.locator('.picker button').first().click()
  const title='Bài tập 160 ô nhịp'
  await page.getByText(title,{exact:false}).click()
  await page.locator('.picker span',{hasText:title}).waitFor()
  await page.locator('.engraving svg').first().waitFor()
  const displayPages=await page.locator('.paper').count()
  const last=page.locator('.paper').last()
  await last.scrollIntoViewIfNeeded()
  await last.locator('svg').first().waitFor()
  await page.locator('.download').click()
  const [popup]=await Promise.all([page.waitForEvent('popup'),
    page.getByText('.pdf (Bản in Clean Sheet)').click()])
  await popup.waitForFunction(()=>document.body.dataset.print==='ready' && document.images.length>0 &&
    [...document.images].every(image=>image.complete && image.naturalWidth>0))
  assert.equal(await popup.title(),title)
  const pages=await popup.locator('section').count()
  if(!assets) assert.ok(pages>1)
  const rendered=await popup.evaluate(async()=>{
    const ids=[]
    for(const img of document.images) {
      const svg=await (await fetch(img.src)).text()
      const doc=new DOMParser().parseFromString(svg,'image/svg+xml')
      ids.push(...Array.from(doc.querySelectorAll('g.measure'),m=>m.id))
    }
    return ids
  })
  const mei=readFileSync(join(assets||'public/sandbox/long','output.mei'),'utf8')
  const measures=[...mei.matchAll(/<measure\b[^>]*?xml:id="([^"]+)"/g)].map(m=>m[1])
  assert.ok(measures.length>0)
  assert.deepEqual(rendered,measures)
  const pdf=await popup.pdf({path:process.env.PRINT_OUTPUT,preferCSSPageSize:true})
  assert.equal((pdf.toString('latin1').match(/\/Type\s*\/Page\b/g)??[]).length,pages)
  assert.ok(!pdf.includes(Buffer.from('/Subtype /Image')), 'Expected vector glyphs')
  assert.deepEqual(errors,[])
  console.log({displayPages,printPages:pages,measures:rendered.length,bytes:pdf.length,title})
} finally {
  await browser.close()
  await server.close()
}
