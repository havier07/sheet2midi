import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

function App() {
  const [status, setStatus] = useState<'pending' | 'ready' | 'error'>('pending')

  async function checkApi() {
    setStatus('pending')
    try {
      const response = await fetch('/api/health', { signal: AbortSignal.timeout(5000) })
      const data = await response.json()
      setStatus(response.ok && data.status === 'ok' ? 'ready' : 'error')
    } catch {
      setStatus('error')
    }
  }

  useEffect(() => { void checkApi() }, [])

  return (
    <main>
      <header>
        <svg viewBox="0 0 48 48" width="48" height="48" aria-hidden="true">
          <rect width="48" height="48" rx="12" fill="#163e39"/>
          <path d="M11 28v-8m7 15V13m7 17V18m7 17V13m7 15v-8"
            stroke="#cbfa98" strokeWidth="3" strokeLinecap="round"/>
        </svg>
        <span>S0 · Môi trường cục bộ</span>
      </header>
      <h1>Sheet2Midi</h1>
      <p role="status" data-state={status}>
        {{ pending: 'Đang kiểm tra kết nối…', ready: 'Đã kết nối với API cục bộ',
          error: 'Không kết nối được với API cục bộ' }[status]}
      </p>
      <button type="button" onClick={checkApi} disabled={status === 'pending'}>
        Kiểm tra lại
      </button>
    </main>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
