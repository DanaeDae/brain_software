import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import { usePlaybackEventMarkers } from '../../src/waveform/usePlaybackEventMarkers'
import { eventsApi } from '../../src/api/events'
import type { PlaybackDisplay } from '../../src/waveform/playback'
export { eventsApi, nextTick }
export function harness(position = 2500, sampleCount = 5000) {
  const playing = ref(false)
  const patientId = ref('test'); const recordId = ref(1); const draggingUid = ref<string | null>(null)
  const display = ref<PlaybackDisplay>({ eeg: [], first_sample_index: 0, sample_count: sampleCount, position, visibleChannels: [0], sensitivity: 50, seconds: 10, viewport: { width: 1168, height: 400, top: 0, left: 0 } })
  let state!: ReturnType<typeof usePlaybackEventMarkers>
  const element = document.createElement('div'); element.hidden = true; document.body.append(element)
  const app = createApp(defineComponent({ setup() { state = usePlaybackEventMarkers({ patientId, recordId, display, sampleRate: 250, sampleCount, draggingUid, playing }); return () => h('span') } }))
  app.mount(element)
  return { state, display, recordId, draggingUid, playing, close() { app.unmount(); element.remove() } }
}
