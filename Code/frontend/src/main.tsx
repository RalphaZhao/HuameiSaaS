import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { App } from './App'
import { ReauthDialog } from './ReauthDialog'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <App />
    <ReauthDialog />
  </BrowserRouter>,
)