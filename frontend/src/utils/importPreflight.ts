import {historySeconds} from './jobTiming.ts'

export interface ImportConfig {
  limits:{max_pages:number;max_images:number;max_upload_bytes:number;supported_extensions:string[]}
  eta:{symbolic:number;pdf:number;image:number}
}

export interface Preflight {
  pdf:boolean
  pages:number|null
  selected:number|null
  blockingErrors:string[]
  warnings:string[]
  eta:[number,number]|null
}

const decode=(bytes:ArrayBuffer)=>new TextDecoder('latin1').decode(bytes)
export function pdfCount(text:string) {
  if(/\/ObjStm\b|\/Prev\b/.test(text)) return null
  const pages=text.match(/\/Type\s*\/Page\b/g)?.length
  return pages || null
}

// Only an unparented /Pages dictionary gives the whole document's count.
// Page leaves, outlines and nested /Pages nodes are common in the trailer slice.
function slicedCount(text:string) {
  if(/\/Prev\b/.test(text)) return null
  let total:number|null=null
  for(const match of text.matchAll(/\/Type\s*\/Pages\b/g)) {
    const pos=match.index
    const start=text.lastIndexOf('<<',pos)
    const end=text.indexOf('>>',pos)
    if(start<0 || end<0 || end-start>65536) continue
    const dict=text.slice(start+2,end)
    if(/\/Parent\b|<<|>>|endobj|\x00/.test(dict)) continue
    const count=/\/Count\s+([1-9]\d{0,6})\b(?!\s+\d+\s+R\b)/.exec(dict)
    if(!count) continue
    if(total!==null && total!==+count[1]) return null
    total=+count[1]
  }
  return total
}

export function selection(range:string,total:number|null,max:number) {
  if(!range.trim()) return total
  if(range.length>1024) throw Error('Khoảng trang quá dài.')
  let last=0,count=0
  for(const part of range.split(',')) {
    const m=/^\s*([1-9]\d{0,6})(?:\s*-\s*([1-9]\d{0,6}))?\s*$/.exec(part)
    if(!m) throw Error('Nhập khoảng trang dạng 1,3-6.')
    const start=+m[1],end=+(m[2]??m[1])
    if(start<=last || end<start) throw Error('Chọn trang tăng dần, không trùng nhau.')
    if(total!==null && end>total) throw Error('Khoảng trang vượt số trang PDF.')
    count+=end-start+1
    if(count>max) throw Error('Chỉ chọn tối đa '+max+' trang.')
    last=end
  }
  return count
}

function format(s:string) {
  if(s.startsWith('%PDF-')) return 'pdf'
  if(/^(?:\x89PNG\r\n\x1a\n|\xff\xd8\xff|II[*+]\0|MM\0[*+]|RIFF....WEBP|....ftyp(?:hei[cxsm]|heif|hevc|hevx|mif1|msf1))/s.test(s)) return 'image'
  if(/^(?:MThd|PK\x03\x04|BCF[ZS]|.FICHIER GUITAR PRO v[345]|\xff\xfe|\xfe\xff|\0<|\0\0)/.test(s)) return 'score'
  if(/^(?:\xef\xbb\xbf)?\s*(?:<|%abc)|(?:^|\t)\*\*kern\b/m.test(s) || (/^X:\s*\d+/m.test(s) && /^K:/m.test(s))) return 'score'
}

function dimensions(bytes:ArrayBuffer) {
  const data=new DataView(bytes)
  if(data.byteLength<24) return
  if(data.getUint32(0)===0x89504e47) return [data.getUint32(16),data.getUint32(20)]
  if(data.getUint16(0)===0xffd8) {
    for(let i=2;i+9<data.byteLength && data.getUint8(i)===255;) {
      const marker=data.getUint8(i+1)
      if(marker===255) {i++;continue}
      if(marker>=192 && marker<=207 && ![196,200,204].includes(marker))
        return [data.getUint16(i+7),data.getUint16(i+5)]
      i+=2+data.getUint16(i+2)
    }
  }
  const signature=decode(bytes.slice(12,16))
  if(signature==='VP8X' && data.byteLength>=30)
    return [24,27].map(i=>1+data.getUint16(i,true)+65536*data.getUint8(i+2))
  if(signature==='VP8 ' && data.byteLength>=30) return [26,28].map(i=>data.getUint16(i,true)&16383)
  if(signature==='VP8L' && data.byteLength>=25) {
    const bits=data.getUint32(21,true)
    return [(bits&16383)+1,((bits>>>14)&16383)+1]
  }
  if(data.getUint32(4)===0x66747970) {
    const i=decode(bytes).indexOf('ispe')
    if(i>0 && i+16<=bytes.byteLength) return [data.getUint32(i+8),data.getUint32(i+12)]
  }
  if([0x4949,0x4d4d].includes(data.getUint16(0))) {
    const le=data.getUint8(0)===73,offset=data.getUint32(4,le)
    let width=0,height=0
    if(offset+2>bytes.byteLength) return
    for(let i=offset+2;i+12<=Math.min(bytes.byteLength,offset+2+12*data.getUint16(offset,le));i+=12) {
      const tag=data.getUint16(i,le)
      const value=data.getUint16(i+2,le)===3?data.getUint16(i+8,le):data.getUint32(i+8,le)
      if(tag===256) width=value
      if(tag===257) height=value
    }
    if(width && height) return [width,height]
  }
}

export async function importPreflight(files:File[],config:ImportConfig|undefined,range:string,signal:AbortSignal):Promise<Preflight> {
  signal.throwIfAborted()
  const result:Preflight={pdf:false,pages:null,selected:null,blockingErrors:[],warnings:[],eta:null}
  const {blockingErrors:errors,warnings}=result
  const limits=config?.limits,max=limits?.max_pages??Infinity
  if(!files.length) return result
  if(files.length>(limits?.max_images??Infinity)) errors.push('Quá số ảnh cho phép.')
  if(files.reduce((n,f)=>n+f.size,0)>(limits?.max_upload_bytes??Infinity)) errors.push('Tổng dung lượng vượt giới hạn tải lên.')
  if(errors.length) return result
  const heads=await Promise.all(files.map(f=>f.slice(0,65536).arrayBuffer()))
  signal.throwIfAborted()
  const kinds=heads.map(h=>format(String.fromCharCode(...new Uint8Array(h.slice(0,8192)))))
  if(kinds.some(k=>!k)) errors.push('Tệp rỗng hoặc không nhận ra định dạng.')
  if(files.length>1 && kinds.some(k=>k!=='image')) errors.push('Chỉ có thể ghép nhiều tệp ảnh.')
  if(limits && files.some(f=>!limits.supported_extensions.includes(f.name.split('.').pop()!.toLowerCase())))
    warnings.push('Đuôi tệp lạ, máy chủ sẽ kiểm tra nội dung.')
  result.pdf=kinds[0]==='pdf' && files.length===1
  if(result.pdf) {
    const file=files[0]
    // Bound the synchronous scan. For large PDFs inspect both ends, never
    // extrapolate the page count from a partial document.
    const full=file.size<=4*1024*1024
    const text=full?decode(await file.arrayBuffer()):decode(heads[0])+'\x00'+decode(await file.slice(-256*1024).arrayBuffer())
    signal.throwIfAborted()
    if(/\/Encrypt\b/.test(text)) errors.push('PDF có mật khẩu. Hãy mở khóa trước khi tải lên.')
    result.pages=full?pdfCount(text):slicedCount(text)
    if(result.pages===null) warnings.push('Chưa xác định được số trang PDF.')
    try {
      result.selected=selection(range,result.pages,max)
      if((result.selected??0)>max) errors.push('Chọn tối đa '+max+' trang trong Tùy chọn nâng cao.')
    } catch(e) {errors.push((e as Error).message)}
  } else if(kinds[0]==='image') {
    result.pages=result.selected=files.length
    heads.forEach((head,i)=>{
      const size=dimensions(head)
      if(size && Math.min(...size)<800) warnings.push('Ảnh '+(i+1)+' dưới 800 px, có thể khó đọc.')
    })
  }
  if(!config) warnings.push('Chưa tải được giới hạn và thời gian dự kiến từ máy chủ.')
  else if(!errors.length) {
    const learned=historySeconds(result.pdf?'pdf':'image')
    const seconds=kinds[0]==='score'?config.eta.symbolic:
      (learned??(result.pdf?config.eta.pdf:config.eta.image))*(result.selected??1)
    result.eta=[Math.max(1,Math.floor(seconds*.65)),Math.max(2,Math.ceil(seconds*1.5))]
  }
  return result
}

export async function cacheCheck(files:File[],range:string,base:string,key:string,signal:AbortSignal) {
  signal.throwIfAborted()
  const timeout=AbortSignal.any([signal,AbortSignal.timeout(950)])
  const digest=(data:ArrayBuffer)=>crypto.subtle.digest('SHA-256',data)
  const parts=await Promise.all(files.map(async f=>{
    const bytes=await f.arrayBuffer()
    timeout.throwIfAborted()
    return digest(bytes)
  }))
  const hash=parts.length===1?parts[0]:await digest(await new Blob(parts).arrayBuffer())
  timeout.throwIfAborted()
  const query=new URLSearchParams({content_hash:Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')})
  if(range) query.set('page_range',range)
  const res=await fetch(base+'/api/jobs/cache-check?'+query,{signal:timeout,cache:'no-store',headers:key?{'X-API-Key':key}:{}})
  if(!res.ok) return null
  return (await res.json()).cache_hit===true
}
