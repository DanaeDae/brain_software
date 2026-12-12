import { createApp } from 'vue'
import { installElementPlus } from '../../src/app/elementPlus'
import ElementPlusTypographyFixture from './ElementPlusTypographyFixture.vue'

export function mount() {
  const target = document.createElement('main')
  document.body.replaceChildren(target)
  const app = createApp(ElementPlusTypographyFixture)
  installElementPlus(app)
  app.mount(target)
}
