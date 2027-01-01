import type {EditableEvent as Row, Score} from '../player/score'
import type {ScoreEdit} from '../sdk/sheet2midiClient'
import {durations} from './editHistory'

export const dotted=['6','3','3/2','3/4','3/8','3/16','3/32']
const letters='C D EF G A B'
const sharps='CCDDEFFGGAAB'
const alterOf=(n:number)=>letters[n%12]===' '?1:0
export const head=(r:Row)=>r.chord_head??r.note_id
export const lane=(r:Row)=>JSON.stringify([r.measure_id,r.part_id,r.staff,r.voice])

export function spelling(r:Row) {
  const pitch=r.pitch!
  const step=r.step??sharps[pitch%12]
  const alter=Number(r.alter??alterOf(pitch))
  return {step,alter,octave:Math.floor((pitch-alter)/12)-1}
}
export function accidentalPitch(r:Row,alter:number) {
  return r.pitch!-spelling(r).alter+alter
}
export function enharmonic(r:Row) {
  const old=spelling(r).alter
  for(const alter of old>=0?[-1,0,1]:[1,0,-1]) {
    const step=letters[(r.pitch!-alter+12)%12]
    if(step!==' ' && old!==alter && Number.isInteger(old)) return {step,alter}
  }
}
export function pitchLabel(r:Row) {
  if(r.pitch==null) return r.rest?'Lặng':'Gõ'
  const {step,alter,octave}=spelling(r)
  return step+(alter===1?'♯':alter===-1?'♭':alter?'('+alter+')':'')+octave
}

const ratio=(s:string)=>{
  const [a,b=1n]=s.split('/').map(BigInt)
  return {a,b}
}
const gcd=(a:bigint,b:bigint):bigint=>b?gcd(b,a%b):a
export function audition(rows:Row[],item:Row,score:Score,tick:number) {
  const step=score.sync.tempo_map.filter(t=>t.tick<=tick).at(-1)!.us_per_qn
  const cursors=new Map<string,number>()
  const onsets=new Map<string,number>()
  const notes=[]
  for(const r of rows) {
    if(r.measure_id!==item.measure_id || r.grace) continue
    const {a,b}=ratio(r.duration_q)
    const us=Number((a*BigInt(step)+b/2n)/b)
    const key=lane(r)
    const start=onsets.get(head(r))??cursors.get(key)??0
    onsets.set(head(r),start)
    cursors.set(key,start+us)
    if(r.pitch==null) continue
    const short=r.articulations?.includes('staccato')
    const velocity=({pp:36,p:50,mp:65,mf:80,f:98,ff:112} as Record<string,number>)[r.dynamic??'']??85
    notes.push({pitch:r.pitch,start_ms:start/1000,end_ms:(start+us*(short?.45:.94))/1000,velocity})
  }
  return notes
}
export function voiceBeats(rows:Row[],item:Row,barCount:number) {
  const {a:total,b:unit}=ratio(item.meter_q??String(barCount))
  const key=lane(item)
  let n=0n,d=1n
  for(const r of rows) {
    if(r.grace || r.note_id!==head(r) || lane(r)!==key) continue
    const {a,b}=ratio(r.duration_q)
    n=n*b+a*d
    d*=b
    const g=gcd(n,d)
    n/=g;d/=g
  }
  const top=n*unit*BigInt(barCount),bottom=d*total
  const g=gcd(top,bottom)
  const value=top%bottom===0n?String(top/bottom):String(top/g)+'⁄'+String(bottom/g)
  return {value,state:top===bottom*BigInt(barCount)?'full':top<bottom*BigInt(barCount)?'short':'over'}
}

function writePitch(node:Element,r:Row,pitch:number,step=sharps[pitch%12],alter=alterOf(pitch)) {
  Object.assign(r,{step,alter:String(alter),pitch,rest:false})
  node.setAttribute('pname',step.toLowerCase())
  node.setAttribute('oct',String(spelling(r).octave))
  for(const a of ['accid','accid.ges','pnum','oct.ges']) node.removeAttribute(a)
  node.querySelector('accid')?.remove()
  const mark=node.ownerDocument.createElementNS(node.namespaceURI,'accid')
  mark.setAttribute('accid',alter===1?'s':alter===-1?'f':'n')
  node.prepend(mark)
}
const rhythmAttrs=['dur','dur.ppq','dots','grace']
function transfer(from:Element,to:Element) {
  for(const name of rhythmAttrs) if(from.hasAttribute(name)) {
    to.setAttribute(name,from.getAttribute(name)!)
    from.removeAttribute(name)
  }
}
function writeLength(node:Element,q:string) {
  const dot=dotted.indexOf(q)
  node.removeAttribute('dur.ppq')
  node.setAttribute('dur',String(2**(dot>=0?dot:durations.indexOf(q))))
  if(dot>=0) node.setAttribute('dots','1')
  else node.removeAttribute('dots')
}

// Discardable MEI. The patch log references MusicXML IDs from the session
// baseline and draft IDs for new notes. No generated SVG is ever persisted.
export function draftView(base:Score,edits:ScoreEdit[]) {
  const doc=new DOMParser().parseFromString(base.mei,'application/xml')
  const rows=structuredClone(base.meta.editor!)
  const nodes=new Map(Array.from(doc.querySelectorAll('note,rest,mRest,syl,space,mSpace'),n=>[n.getAttribute('xml:id'),n]))
  const ids=new Map(rows.map(r=>[r.mei_xml_id,r]))
  const byId=new Map(rows.map(r=>[r.note_id,r]))
  // Older cached jobs predate the chord and spelling fields.
  for(const r of rows) {
    const node=nodes.get(r.mei_xml_id)
    const chord=node?.closest('chord')
    if(chord && !r.chord_head) r.chord_head=ids.get(chord.querySelector('note')!.getAttribute('xml:id')!)?.note_id
    if(!r.step && node?.getAttribute('pname')) {
      r.step=node.getAttribute('pname')!.toUpperCase()
      r.alter=String(r.pitch!-12*(Number(node.getAttribute('oct'))+1)-letters.indexOf(r.step))
    }
  }
  function make(name:string,id?:string) {
    const el=doc.createElementNS(doc.documentElement.namespaceURI,name)
    if(id) {
      el.setAttributeNS('http://www.w3.org/XML/1998/namespace','xml:id',id)
      nodes.set(id,el)
    }
    return el
  }
  for(const c of edits) {
    const r=byId.get(c.note_id)!
    const node=nodes.get(r.mei_xml_id)
    if(!node) continue
    const chord=node.closest('chord')
    const token=chord??node
    const measure=node.closest('measure')!
    const group=chord?rows.filter(m=>head(m)===head(r)):[r]
    switch(c.op) {
      case 'UPDATE_PITCH':writePitch(node,r,c.pitch);break
      case 'SET_ACCIDENTAL':{
        const alter={sharp:1,flat:-1,natural:0}[c.accidental]
        writePitch(node,r,accidentalPitch(r,alter),spelling(r).step,alter)
        break
      }
      case 'ENHARMONIC':{
        const other=enharmonic(r)
        if(other) writePitch(node,r,r.pitch!,other.step,other.alter)
        break
      }
      case 'UPDATE_DURATION':
      case 'TOGGLE_DOT':{
        const q=c.op==='UPDATE_DURATION'?c.duration_q:
          dotted[durations.indexOf(r.duration_q)]??durations[dotted.indexOf(r.duration_q)]
        if(!q) break
        for(const member of group) member.duration_q=q
        if(token.localName==='mRest') {
          const rest=make('rest',r.mei_xml_id)
          writeLength(rest,q);token.replaceWith(rest)
        } else writeLength(token,q)
        break
      }
      case 'UPDATE_LYRIC':{
        let line=r.lyrics.find(l=>l.verse===c.verse)
        if(!line) {
          line={verse:c.verse,text:'',mei_syl_id:null,text_warning:false}
          r.lyrics.push(line)
        }
        line.text=c.text
        let syl=line.mei_syl_id && nodes.get(line.mei_syl_id)
        if(!syl) {
          const verse=make('verse')
          verse.setAttribute('n',c.verse)
          line.mei_syl_id='syl_'+r.mei_xml_id+'_'+r.lyrics.indexOf(line)
          syl=make('syl',line.mei_syl_id)
          verse.append(syl);node.append(verse)
        }
        syl.textContent=c.text.normalize('NFC')
        break
      }
      case 'ADD_CHORD_MEMBER':
      case 'INSERT_NOTE':
      case 'INSERT_REST':{
        const id=c.new_id!
        const added:Row={...r,note_id:id,mei_xml_id:id,chord_head:id,lyrics:[],grace:false,
          dynamic:null,articulations:[],pitch:null,step:null,rest:c.op==='INSERT_REST'}
        const child=make(added.rest?'rest':'note',id)
        if(c.op!=='INSERT_REST') writePitch(child,added,c.pitch)
        if(c.op==='ADD_CHORD_MEMBER') {
          added.chord_head=head(r)
          added.grace=r.grace
          const wrap=chord??make('chord')
          if(!chord) {transfer(node,wrap);node.replaceWith(wrap);wrap.append(node)}
          wrap.append(child)
        } else {
          added.duration_q=c.duration_q
          writeLength(child,c.duration_q)
          token.after(child)
        }
        rows.splice(rows.indexOf(group.at(-1)!)+1,0,added)
        byId.set(id,added)
        break
      }
      case 'DELETE_EVENT':{
        rows.splice(rows.indexOf(r),1)
        node.remove()
        if(chord) {
          const rest=group.filter(m=>m!==r)
          for(const m of rest) m.chord_head=rest[0].note_id
          if(rest.length===1) {
            const child=nodes.get(rest[0].mei_xml_id)!
            transfer(chord,child);chord.replaceWith(child)
          }
        }
        break
      }
      case 'TOGGLE_REST':{
        const child=make(r.rest?'note':'rest',r.mei_xml_id)
        transfer(node,child)
        if(r.rest) {
          if(!child.hasAttribute('dur')) writeLength(child,r.duration_q)
          writePitch(child,r,c.pitch??60)
        } else Object.assign(r,{rest:true,pitch:null,step:null,lyrics:[],dynamic:null,articulations:[]})
        node.replaceWith(child)
        break
      }
      case 'TOGGLE_ARTICULATION':{
        const value={staccato:'stacc',accent:'acc',tenuto:'ten'}[c.articulation]
        const a=r.articulations??=[]
        if(a.includes(c.articulation)) {
          a.splice(a.indexOf(c.articulation),1)
          node.querySelector('artic[artic="'+value+'"]')?.remove()
        } else {
          a.push(c.articulation)
          const mark=make('artic');mark.setAttribute('artic',value);node.append(mark)
        }
        break
      }
      case 'SET_DYNAMIC':{
        r.dynamic=c.dynamic
        const ref='#'+r.mei_xml_id
        for(const mark of measure.querySelectorAll('dynam')) if(mark.getAttribute('startid')===ref) mark.remove()
        if(c.dynamic) {
          const mark=make('dynam')
          mark.setAttribute('startid',ref);mark.textContent=c.dynamic;measure.append(mark)
        }
        break
      }
      case 'MOVE_VOICE':{
        const staff=Number(node.closest('staff')?.getAttribute('n')??1)
        token.setAttribute('staff',String(staff-Number(r.staff)+c.staff))
        token.setAttribute('stem.dir',c.voice===2?'down':'up')
        for(const m of group) Object.assign(m,{voice:String(c.voice),staff:String(c.staff)})
        break
      }
      case 'TOGGLE_TIE':{
        const ref='#'+r.mei_xml_id
        const existing=[...measure.querySelectorAll('tie')].find(t=>t.getAttribute('startid')===ref)
        if(existing) existing.remove()
        else {
          const target=rows.slice(rows.indexOf(group.at(-1)!)+1).find(m=>m.voice===r.voice &&
            m.part_id===r.part_id && m.staff===r.staff && !m.grace)
          const match=target && rows.find(m=>head(m)===head(target) && m.pitch===r.pitch)
          if(match) {
            const tie=make('tie')
            tie.setAttribute('startid',ref);tie.setAttribute('endid','#'+match.mei_xml_id)
            measure.append(tie)
          }
        }
        break
      }
    }
  }
  return {...base,meta:{...base.meta,editor:rows},mei:edits.length?new XMLSerializer().serializeToString(doc):base.mei}
}
