import { createApp, h, ref } from 'vue'
import ImpedanceDialog from '../../src/components/busi/acquisition/ImpedanceDialog.vue'
import EegElectrodeMap from '../../src/components/busi/acquisition/EegElectrodeMap.vue'
import { installElementPlus } from '../../src/app/elementPlus'

export function mountElectrodeMap() {
  const channels = ref<8 | 16 | 32>(8)
  const target = document.createElement('div')
  target.style.maxWidth = '640px'
  document.body.replaceChildren(target)
  window.addEventListener('expand-electrode-map-fixture', () => { channels.value = channels.value === 8 ? 16 : 32 })
  createApp({
    render: () => h(EegElectrodeMap, {
      channels: channels.value,
      presentation: { Fp1: { text: '脱落', label: 'Fp1，电极脱落', tone: 'red' } },
    }),
  }).mount(target)
}

export function mount() {
  const readingsOhms = ref<Record<number, number>>({
    1: 50_000, 2: 50_001, 3: 100_000, 4: 100_001, 6: -1, 7: Infinity, 8: 0,
  })
  window.addEventListener('update-impedance-fixture', () => {
    readingsOhms.value = { 1: 20_000, 3: 40_000, 4: 40_001, 8: 0 }
  }, { once: true })
  const target = document.createElement('div')
  document.body.append(target)
  const app = createApp({ render: () => h(ImpedanceDialog, { channels: 8, readingsOhms: readingsOhms.value }) })
  installElementPlus(app)
  app.mount(target)
}
