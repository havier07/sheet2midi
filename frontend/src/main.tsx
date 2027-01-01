import { createRoot } from 'react-dom/client'
import App from './App'
import './style.css'
import './motion.css'
import { Tooltip } from './components/Tooltip'

import { initializeMotion } from './motion'

initializeMotion()
createRoot(document.getElementById('root')!).render(<><App /><Tooltip /></>)
