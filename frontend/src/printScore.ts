// Separate pagination keeps playback, zoom and the live seven-page LRU untouched.
export async function printScore(mei:string, title:string, composer='') {
  const popup=window.open('','_blank')
  if(!popup) throw new Error('Hãy cho phép cửa sổ bật lên để in bản nhạc.')
  popup.opener=null
  const doc=popup.document
  doc.title=title.normalize('NFC')
  const style=doc.createElement('style')
  style.textContent=`
    @page { size:A4 portrait; margin:0 }
    body { margin:0; background:#e2e8f0; color:#111; font:16px system-ui }
    section { width:210mm; height:296.8mm; box-sizing:border-box; padding:10mm;
      margin:0 auto; background:white; break-inside:avoid; display:flex; flex-direction:column }
    section+section { break-before:page }
    header { text-align:center; font:600 15pt/10mm Georgia,serif; overflow:hidden;
      white-space:nowrap; text-overflow:ellipsis; height:10mm }
    header:has(small) { line-height:6mm }
    header small { display:block; font:italic 10pt/4mm Georgia,serif }
    img { display:block; width:190mm; height:259mm; object-fit:contain }
    footer { text-align:center; font-size:10pt; line-height:7mm }
    @media screen { section { margin-block:16px; box-shadow:0 6px 20px #0002 } }
  `
  doc.head.append(style)
  const progress=doc.createElement('p')
  progress.textContent='Đang dàn trang A4…'
  doc.body.append(progress)
  const worker=new Worker(new URL('./workers/verovio.worker.ts',import.meta.url),{type:'module'})
  const urls:string[]=[]
  popup.addEventListener('pagehide',()=>urls.forEach(url=>URL.revokeObjectURL(url)),{once:true})
  try {
    await new Promise<void>((resolve,reject)=>{
      let count=0
      const timer=setInterval(()=>{
        if(popup.closed) {clearInterval(timer);resolve()}
      },400)
      function finish(error?:unknown) {
        clearInterval(timer)
        if(error) reject(error)
        else resolve()
      }
      worker.onerror=()=>finish(new Error('Không thể khởi tạo Verovio'))
      worker.onmessage=async ({data})=>{
        try {
          if(data.error) throw new Error(data.error)
          if(data.count) count=data.count
          else {
            const section=doc.createElement('section')
            const heading=doc.createElement('header')
            heading.textContent=doc.title
            if(composer && data.page===1) {
              const credit=doc.createElement('small')
              credit.textContent=composer
              heading.append(credit)
            }
            const image=doc.createElement('img')
            // Isolated SVG documents avoid collisions between glyph IDs.
            image.src=URL.createObjectURL(new Blob([data.svg],{type:'image/svg+xml'}))
            urls.push(image.src)
            const footer=doc.createElement('footer')
            footer.textContent=data.page+' / '+count
            section.append(heading,image,footer)
            doc.body.append(section)
            await image.decode()
            if(data.page===count) return finish()
          }
          const page=(data.page??0)+1
          progress.textContent=`Đang dàn trang ${page} / ${count}…`
          worker.postMessage({revision:1,page})
        } catch(error) {finish(error)}
      }
      worker.postMessage({revision:1,mei,width:1900,height:2590,measures:[]})
    })
    if(popup.closed) return
    progress.remove()
    await doc.fonts.ready
    popup.focus()
    popup.print()
  } catch(error) {
    popup.close()
    throw error
  } finally {worker.terminate()}
}
