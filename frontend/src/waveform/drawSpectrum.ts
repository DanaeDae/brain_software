import type { SpectrumFrame } from './spectrum'

export function drawSpectrum(canvas: HTMLCanvasElement, options: {
  spectrum?: SpectrumFrame
  from?: SpectrumFrame
  progress?: number
  rate: number
  maxFrequency: number
  maxAmplitude: number
  logarithmic: boolean
  selectedChannels: number[]
  channelOrder: number[]
}) {
  const { rate, maxFrequency, maxAmplitude, logarithmic, selectedChannels, channelOrder, spectrum } = options
  const width = canvas.clientWidth, height = canvas.clientHeight
  const left = 48, right = width - 18, top = 14, bottom = height - 42
  if (right <= left || bottom <= top || rate <= 0) return
  const ratio = window.devicePixelRatio || 1
  const bitmapWidth = Math.ceil(width * ratio), bitmapHeight = Math.ceil(height * ratio)
  if (canvas.width !== bitmapWidth) canvas.width = bitmapWidth
  if (canvas.height !== bitmapHeight) canvas.height = bitmapHeight
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  const styles = getComputedStyle(canvas)
  const color = (name: string) => styles.getPropertyValue('--eeg-color-' + name).trim()
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  ctx.clearRect(0, 0, width, height)
  ctx.font = `${styles.getPropertyValue('--eeg-font-caption-size')} ${styles.fontFamily}`
  ctx.strokeStyle = color('divider')
  ctx.fillStyle = color('secondary')
  ctx.lineWidth = 1

  const xMax = Math.min(maxFrequency, rate / 2)
  const yMin = logarithmic ? 0.1 : 0
  const plotX = (frequency: number) => left + frequency / xMax * (right - left)
  const plotY = (amplitude: number) => {
    const fraction = logarithmic
      ? Math.log10(Math.max(0.01, amplitude) / yMin) / Math.log10(maxAmplitude / yMin)
      : amplitude / maxAmplitude
    return bottom - fraction * (bottom - top)
  }

  const yTicks = logarithmic
    ? [...[0.1, 1, 10, 100].filter(tick => tick < maxAmplitude), maxAmplitude]
    : Array.from({ length: 5 }, (_, index) => index * maxAmplitude / 4)
  ctx.textBaseline = 'middle'
  ctx.textAlign = 'right'
  for (const tick of yTicks) {
    const y = plotY(tick)
    ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke()
    ctx.fillText(String(tick), left - 6, y, left - 12)
  }
  ctx.textAlign = 'center'
  const divisions = width < 270 ? 2 : 4
  for (let index = 0; index <= divisions; index++) {
    const value = xMax * index / divisions
    const x = plotX(value)
    ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke()
    ctx.fillText(String(Number(value.toFixed(2))), x, bottom + 12)
  }
  ctx.fillText('频率 (Hz)', (left + right) / 2, height - 9)
  ctx.save()
  ctx.translate(8, (top + bottom) / 2)
  ctx.rotate(-Math.PI / 2)
  ctx.fillText('幅值 (µV)', 0, 0)
  ctx.restore()

  if (!spectrum?.amplitudes) return
  const step = rate / spectrum.window_size
  ctx.save()
  ctx.beginPath(); ctx.rect(left, top, right - left, bottom - top); ctx.clip()
  for (const channel of selectedChannels) {
    const bins = spectrum.amplitudes[channelOrder[channel] ?? channel]
    if (!bins) continue
    const previous = options.from?.amplitudes?.[channelOrder[channel] ?? channel]
    ctx.strokeStyle = color(`channel-${String(channel % 32 + 1).padStart(2, '0')}`)
    ctx.beginPath()
    for (let bin = 1; bin < bins.length && bin <= Math.ceil(xMax / step); bin++) {
      const x = plotX(bin * step)
      let y = plotY(bins[bin]!)
      const prior = previous?.[bin]
      if (prior !== undefined && options.progress !== undefined) {
        const fromY = plotY(prior)
        y = fromY + (y - fromY) * options.progress
      }
      if (bin === 1) ctx.moveTo(x, y)
      else ctx.lineTo(x, y)
    }
    ctx.stroke()
  }
  ctx.restore()
}
