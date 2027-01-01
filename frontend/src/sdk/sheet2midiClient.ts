export interface Submission {
  job_id:string
  sse_url:string
  status_url:string
  cache_hit:boolean
  status?:Progress['status']
  export_formats?:ExportFormat[]
}
export type ExportFormat='midi'|'expressive-midi'|'musicxml'|'mxl'|'mei'|'mscz'
export interface JobDiagnostic {
  code:string
  subcode:string
  stage:string
  message:string
  user_message:string
  user_action:string
  technical_detail:string
  context:Record<string,unknown>
}
export class JobRequestError extends Error {
  detail:JobDiagnostic
  constructor(detail:JobDiagnostic) {
    super(detail.user_message || detail.message)
    this.detail=detail
  }
}
export interface StageEstimate {
  stage:string
  label:string
  estimated_seconds:number
  elapsed_seconds:number
  status:'pending'|'running'|'completed'|'failed'|'cancelled'
}
export interface Progress {
  job_id:string
  seq_id?:number
  status:'queued'|'running'|'completed'|'completed_with_warnings'|'failed'|'cancelled'
  stage:string
  progress:number
  message:string
  error?:JobDiagnostic
  created_at?:string
  total_estimated_seconds?:number
  elapsed_seconds?:number
  eta_seconds?:number
  stage_estimates?:StageEstimate[]
}
export interface JobOptions {
  directUpload?:boolean
  page_range?:string
  idempotencyKey?:string
  manual_corners?:unknown
  compiler_options?:Record<string,unknown>
  webhook_url?:string
  signal?:AbortSignal
}

export type ScoreEdit = {note_id:string;new_id?:string} & (
  | {op:'UPDATE_PITCH';pitch:number}
  | {op:'UPDATE_DURATION';duration_q:string}
  | {op:'INSERT_REST';duration_q:string;position?:'before'|'after'}
  | {op:'INSERT_NOTE';pitch:number;duration_q:string}
  | {op:'TOGGLE_TIE'|'DELETE_EVENT'}
  | {op:'UPDATE_LYRIC';verse:string;text:string}
  | {op:'SET_ACCIDENTAL';accidental:'sharp'|'flat'|'natural'}
  | {op:'ENHARMONIC'|'TOGGLE_DOT'}
  | {op:'ADD_CHORD_MEMBER';pitch:number}
  | {op:'TOGGLE_REST';pitch?:number}
  | {op:'TOGGLE_ARTICULATION';articulation:'staccato'|'accent'|'tenuto'}
  | {op:'SET_DYNAMIC';dynamic:'pp'|'p'|'mp'|'mf'|'f'|'ff'|null}
  | {op:'MOVE_VOICE';staff:number;voice:number}
)

export class Sheet2MidiClient {
  readonly baseUrl:string
  readonly apiKey:string
  constructor(baseUrl='', apiKey='') {
    this.baseUrl=baseUrl.replace(/\/$/,'')
    this.apiKey=apiKey
  }

  private async request(path:string, init:RequestInit={}) {
    const headers=new Headers(init.headers)
    if(this.apiKey) headers.set('X-API-Key',this.apiKey)
    const res=await fetch(this.baseUrl+path,{...init,headers})
    if(!res.ok && res.status!==304) {
      const detail=(await res.json().catch(()=>null))?.detail
      if(detail?.code) throw new JobRequestError(detail)
      throw new Error(res.status+' · '+(typeof detail==='string'?detail:res.statusText))
    }
    return res
  }

  async submitJob(files:File|File[], options:JobOptions={}):Promise<Submission> {
    const body=new FormData()
    if(options.directUpload) {
      const list=Array.isArray(files)?files:[files]
      for(const file of list) {
        const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer())
        const sha256=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('')
        const ticket=await (await this.request('/api/v1/uploads/presign',{
          method:'POST',headers:{'Content-Type':'application/json'},signal:options.signal,
          body:JSON.stringify({content_length:file.size,sha256})
        })).json()
        // Fetch derives the signed Content-Length from the Blob. Never forward
        // the application's X-API-Key or cookies to the storage provider.
        const put=await fetch(ticket.url,{method:'PUT',body:file,headers:ticket.headers,
          credentials:'omit',redirect:'error',signal:options.signal})
        if(!put.ok) throw new Error('E106 · HTTP '+put.status)
        body.append('upload_key',ticket.upload_key)
      }
      body.append('filename',list[0].name)
    } else if(Array.isArray(files)) files.forEach(file=>body.append('files[]',file))
    else body.append('file',files)
    for(const key of ['manual_corners','compiler_options'] as const)
      if(options[key]!==undefined) body.append(key,JSON.stringify(options[key]))
    if(options.page_range) body.append('page_range',options.page_range)
    if(options.webhook_url) body.append('webhook_url',options.webhook_url)
    const headers=options.idempotencyKey ? {'Idempotency-Key':options.idempotencyKey} : undefined
    return (await this.request('/api/v1/jobs',{method:'POST',body,headers,signal:options.signal})).json()
  }

  subscribeProgress(job:Submission, next:(event:Progress)=>void, fail:(error:Error)=>void=()=>{}) {
    const controller=new AbortController()
    let source:EventSource|undefined, timer:ReturnType<typeof setTimeout>|undefined
    let errors=0, etag='', last=0
    function close() {
      controller.abort()
      source?.close()
      clearTimeout(timer)
    }
    function receive(event:Progress) {
      if(controller.signal.aborted || (event.seq_id && event.seq_id<=last)) return
      last=event.seq_id??last
      next(event)
      if(!['queued','running'].includes(event.status)) close()
    }
    const poll=async()=>{
      try {
        const res=await this.request(job.status_url,{signal:controller.signal,
          headers:etag?{'If-None-Match':etag}:{}})
        if(res.status!==304) {
          etag=res.headers.get('etag')??''
          receive(await res.json())
        }
        if(!controller.signal.aborted) timer=setTimeout(poll,1500)
      } catch(e) {
        if(!controller.signal.aborted) {close();fail(e as Error)}
      }
    }
    const connect=()=>{
      if(typeof EventSource==='undefined' || errors>=3) {void poll();return}
      const url=new URL(this.baseUrl+job.sse_url,globalThis.location?.href)
      if(last) url.searchParams.set('after_id',String(last))
      source=new EventSource(url)
      source.onmessage=e=>receive(JSON.parse(e.data))
      source.onerror=()=>{
        source?.close()
        if(!controller.signal.aborted) timer=setTimeout(connect,++errors*350)
      }
    }
    connect()
    return close
  }

  async cancelJob(id:string) {
    return (await this.request('/api/v1/jobs/'+encodeURIComponent(id),{method:'DELETE'})).json()
  }

  async exportScore(id:string, format:ExportFormat) {
    const res=await this.request('/api/v1/jobs/'+encodeURIComponent(id)+'/export/'+format,
      {cache:'no-store'})
    const encoded=res.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
    return {blob:await res.blob(),filename:encoded?decodeURIComponent(encoded):undefined}
  }

  async patchScore(id:string, version:number, changes:unknown) {
    return (await this.request('/api/v1/jobs/'+encodeURIComponent(id)+'/score',{
      method:'PATCH',headers:{'If-Match':String(version),'Content-Type':'application/json'},
      body:JSON.stringify(changes)
    })).json()
  }
  async restoreScore(id:string,version:number) {
    return (await this.request('/api/v1/jobs/'+encodeURIComponent(id)+'/score/restore',{
      method:'POST',headers:{'If-Match':String(version)}
    })).json()
  }
}
