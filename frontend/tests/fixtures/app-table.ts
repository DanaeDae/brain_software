import { createApp } from 'vue'
import AppTableFixture from './AppTableFixture.vue'

// Deliberately do not import app/main, workstation.css or any app-wide theme:
// a consumer importing AppTable must receive its standard UI automatically.
createApp(AppTableFixture).mount('#fixture')
