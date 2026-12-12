export interface PeriodicMeasurement { cycles: number; frequencyHz?: number }

function risingCrossings(values: number[], reference = values) {
  const ordered = [...reference].sort((a, b) => a - b)
  const low = ordered[Math.floor((ordered.length - 1) * 0.05)]!
  const high = ordered[Math.ceil((ordered.length - 1) * 0.95)]!
  const span = high - low
  if (!(span > 0)) return []

  // Use a robust midlevel and require travel through both sides of the
  // hysteresis band before accepting another interpolated rising crossing.
  const mid = low + span / 2
  const hysteresis = span * 0.1
  let armed = values[0]! <= mid - hysteresis
  let candidate: number | undefined
  const crossings: number[] = []
  for (let index = 1; index < values.length; index++) {
    const previous = values[index - 1]!
    const value = values[index]!
    if (value <= mid - hysteresis) {
      armed = true
      candidate = undefined
    } else if (armed) {
      if (previous <= mid && value > mid) candidate = index - 1 + (mid - previous) / (value - previous)
      if (value >= mid + hysteresis && candidate !== undefined) {
        crossings.push(candidate)
        armed = false
      }
    }
  }
  return crossings
}

export function measurePeriods(values: number[], start: number, end: number, rate: number, peakToPeak: number) {
  const inside = risingCrossings(values, values.slice(start, end)).filter(crossing => {
    const boundary = Math.ceil(crossing)
    return start <= boundary && boundary <= end
  })
  // A short selection may borrow context for timing. Only full cycles and
  // samples within the selection can contribute to its amplitude.
  const crossings = inside.length >= 3 ? inside : risingCrossings(values)
  const fallback = { amplitude: peakToPeak, periodic: { cycles: 0 } satisfies PeriodicMeasurement }
  if (crossings.length < 3) return fallback

  const intervals = crossings.slice(1).map((next, index) => next - crossings[index]!)
  const ordered = [...intervals].sort((a, b) => a - b)
  const middle = Math.floor(ordered.length / 2)
  const median = (ordered[middle]! + ordered[Math.ceil(ordered.length / 2) - 1]!) / 2
  if (median < 4 || intervals.some(value => Math.abs(value - median) > Math.max(1, median * 0.1))) return fallback

  // Measuring across the stable run reduces sample-quantization error at square-wave edges.
  const period = (crossings.at(-1)! - crossings[0]!) / intervals.length
  const periodic: PeriodicMeasurement = { cycles: 0, frequencyHz: rate / period }
  if (end - start <= period + 0.5) return { amplitude: peakToPeak, periodic }

  let total = 0
  for (let index = 1; index < crossings.length; index++) {
    const first = Math.ceil(crossings[index - 1]!)
    const stop = Math.ceil(crossings[index]!)
    if (first < start || stop > end) continue
    const samples = values.slice(first, stop)
    total += Math.max(...samples) - Math.min(...samples)
    periodic.cycles++
  }
  if (!periodic.cycles) return fallback
  return { amplitude: total / periodic.cycles, periodic }
}
