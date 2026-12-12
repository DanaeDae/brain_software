import { createApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installElementPlus } from '../app/elementPlus'
import '../assets/tokens.css'
import '../assets/styles.css'
import '../assets/element-theme.css'
import '../assets/workstation.css'
import '../assets/eeg-waveform-dialog.css'
import Lab from './Lab.vue'
const app = createApp(Lab)
installElementPlus(app)
app.use(createRouter({ history: createMemoryHistory(), routes: [] }))
app.mount('#app')
