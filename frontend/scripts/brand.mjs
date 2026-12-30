// Run npm run brand with local Chrome (or set CHROME_PATH). No network assets.
import { chromium } from 'playwright-core'
import { readFileSync, writeFileSync } from 'node:fs'

const mark=readFileSync('public/favicon.svg','utf8')
const browser=await chromium.launch(process.env.CHROME_PATH ?
  {executablePath:process.env.CHROME_PATH} : {channel:'chrome'})
try {
  const page=await browser.newPage({viewport:{width:1200,height:630},deviceScaleFactor:1})
  await page.setContent('<style>body{margin:0}svg{display:block}</style>'+mark)
  async function png(size,path) {
    await page.locator('svg').evaluate((el,s)=>el.style.width=s+'px',size)
    return page.screenshot({path,omitBackground:true,clip:{x:0,y:0,width:size,height:size}})
  }
  const sizes=[16,32,48]
  const header=Buffer.alloc(6+16*sizes.length)
  header.writeUInt16LE(1,2)
  header.writeUInt16LE(sizes.length,4)
  let offset=header.length
  const frames=[header]
  for(const [i,size] of sizes.entries()) {
    const data=await png(size)
    const at=6+i*16
    header[at]=header[at+1]=size
    header.writeUInt16LE(1,at+4)
    header.writeUInt16LE(32,at+6)
    header.writeUInt32LE(data.length,at+8)
    header.writeUInt32LE(offset,at+12)
    offset+=data.length
    frames.push(data)
  }
  writeFileSync('public/favicon.ico',Buffer.concat(frames))
  for(const size of [192,512]) await png(size,`public/icon-${size}.png`)
  await page.locator('svg>rect').evaluate(el=>el.setAttribute('rx','0'))
  await png(180,'public/apple-touch-icon.png')

  const fonts=['latin','vietnamese'].map(subset=>{
    const font=readFileSync(`node_modules/@fontsource/noto-sans/files/noto-sans-${subset}-700-normal.woff2`)
    return `@font-face{font-family:${subset};src:url(data:font/woff2;base64,${font.toString('base64')})}`
  }).join('')
  const bars=Array.from({length:41},(_,i)=>{
    const height=Math.round(22+150*(1+Math.cos(i*.45))*(.25+.75*Math.sin(i*.084)**2))
    return `<rect x="${i*14}" y="${220-height/2}" width="8" height="${height}" rx="4"
      fill="url(#a)" opacity="${.2+.75*Math.sin(i*.078)}"/>`
  }).join('')
  await page.setContent(`<!doctype html><meta charset="utf-8"><style>${fonts}
    body{margin:0;height:100vh;overflow:hidden;color:#f1f5ff;background:radial-gradient(ellipse at 85% 30%,#16484e,transparent 48%),
      radial-gradient(ellipse at 20% 120%,#213564,transparent 57%),#0f172a;font-family:latin,vietnamese}
    main{padding:116px 0 0 74px}
    header{display:flex;align-items:center;gap:24px;font-size:84px;letter-spacing:-5px}
    header svg{width:94px}
    p{font-size:46px;line-height:1.35;letter-spacing:-1.6px;margin:58px 0 0}
    span{color:#76efd2}
    aside{position:absolute;right:-53px;top:117px;width:530px;transform:rotate(-12deg)}
    aside svg{width:100%}
  </style><main><header>${mark}Sheet2Midi</header>
    <p>Chuyển đổi Bản nhạc PDF,<br>Ảnh chụp &amp; MusicXML<br>sang <span>MIDI chuẩn phòng thu</span></p>
    <aside><svg viewBox="0 0 580 480" fill="none">
      <defs><linearGradient id="a" x2="0" y2="1"><stop stop-color="#86ffe2"/><stop offset="1" stop-color="#6694ff"/></linearGradient></defs>
      ${[0,1,2,3,4].map(i=>`<path d="M0 ${130+i*45}H580" stroke="#91fff2" stroke-opacity=".24" stroke-width="2"/>`).join('')}
      ${bars}
      <g transform="translate(130,73) scale(5.2)" fill="#f1fffc">
        ${mark.slice(mark.indexOf('<path'),mark.indexOf('</g>'))}
      </g>
    </svg></aside></main>`)
  await page.evaluate(()=>document.fonts.ready)
  await page.screenshot({path:'public/og-preview.png'})
} finally {await browser.close()}
