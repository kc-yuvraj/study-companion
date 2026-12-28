import ReactDOM from 'react-dom/client'
import '@fontsource-variable/manrope'
import 'katex/dist/katex.min.css'
import './styles/index.css'
import App from './App'
import { applyTheme, loadPreferences } from './lib/preferences'

applyTheme(loadPreferences().theme)

ReactDOM.createRoot(document.getElementById('root')!).render(<App />)
