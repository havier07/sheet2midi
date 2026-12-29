import { render, type RollData, type RollMessage, type RollView } from '../player/pianoRoll'

let ctx: OffscreenCanvasRenderingContext2D | null
let score: RollData
let view: RollView
self.onmessage = ({data}: MessageEvent<RollMessage>) => {
  if ('canvas' in data) {
    ctx = data.canvas.getContext('2d',{alpha:false})
    score = data.data
    if (!ctx) postMessage('fallback')
  } else if ('view' in data) view = data.view
  else if (ctx) {
    render(ctx,score,view,data)
    postMessage('drawn')
  }
}
