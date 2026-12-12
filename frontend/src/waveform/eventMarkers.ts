import type { WaveformEventMarker } from '../types/events'
import { playbackPlotBounds, playbackScale, type PlaybackDisplay } from './playback'
export function markerSampleAt(display: PlaybackDisplay, rate: number, sampleCount: number, x: number): number | null {
  const bounds = playbackPlotBounds(display)
  const { pixelsPerSecond } = playbackScale(display.viewport.width, display.seconds)
  const max = Math.min(sampleCount - 1, Math.floor(display.position) - 1)
  if (rate <= 0 || pixelsPerSecond <= 0 || max < 0 || x < bounds.left || x > bounds.right) return null
  const value = display.position - display.seconds * rate + (x - bounds.left) / pixelsPerSecond * rate
  // Blank negative time is not a valid drop target.
  if (value < -0.5 || value > max + 1) return null
  return Math.max(0, Math.min(max, Math.round(value)))
}
export function markerXAt(display: PlaybackDisplay, rate: number, sampleIndex: number): number | null {
  const start = display.position - display.seconds * rate
  if (rate <= 0 || sampleIndex < 0 || sampleIndex < start || sampleIndex >= Math.floor(display.position)) return null
  return playbackPlotBounds(display).left + (sampleIndex - start) / rate * playbackScale(display.viewport.width, display.seconds).pixelsPerSecond
}
export function hitMarkers<T extends WaveformEventMarker>(markers: T[], display: PlaybackDisplay, rate: number, x: number, tolerance = 4) {
  return markers.map(marker => ({ marker, x: markerXAt(display, rate, marker.sample_index) }))
    .filter((item): item is { marker: T; x: number } => item.x !== null && Math.abs(item.x - x) <= tolerance)
    .sort((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x) || a.marker.sample_index - b.marker.sample_index || a.marker.marker_uid.localeCompare(b.marker.marker_uid))
    .map(item => item.marker)
}
