import { createRoot } from 'react-dom/client'
import App from './App'
import './style.css'
import './motion.css'
import { Tooltip } from './components/Tooltip'

createRoot(document.getElementById('root')!).render(<><App /><Tooltip /></>)
