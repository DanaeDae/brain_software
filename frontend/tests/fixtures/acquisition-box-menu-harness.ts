import { createApp, h, ref } from 'vue'
import WorkstationStatus from '../../src/components/busi/workstation/parts/WorkstationStatus.vue'
import { installElementPlus } from '../../src/app/elementPlus'

export function mount(name = '采集盒 A') {
  const devices = ref([
    { id: 1, name, connected: true, previouslyConnected: false, batteryPercentage: 51, confirming: false },
    { id: 2, name: '采集盒 B', connected: false, previouslyConnected: true, confirming: false },
    { id: 3, name: '从未连接的设备', connected: false, previouslyConnected: false, confirming: false },
  ])
  document.querySelector('#app')?.remove()
  const target = document.createElement('div')
  target.style.cssText = 'display:flex;justify-content:flex-end;padding:24px;background:var(--eeg-color-page)'
  document.body.append(target)
  const app = createApp({ render: () => h(WorkstationStatus, { showAcquisitionBox: true, acquisitionDevices: devices.value }) })
  installElementPlus(app)
  app.mount(target)
  ;(window as any).acquisitionBoxHarness = {
    setBatteryLevel(batteryPercentage: number) { devices.value[0] = { ...devices.value[0]!, batteryPercentage } },
    setConfirming(confirming: boolean) { devices.value[0] = { ...devices.value[0]!, confirming } },
    disconnect() { devices.value[0] = { ...devices.value[0]!, connected: false, previouslyConnected: true } },
  }
}
