export interface EventLabel { uid: string; name: string; x: number }
export interface EventLabelPlacement extends EventLabel { width: number; offsetX: number }

// Names stay in one header row. Small overlaps are preferable to a jumping plot.
export function layoutEventLabels(items: EventLabel[], viewportWidth: number, measure: (text: string) => number, selectedUid?: string | null, maxShift = 32, step = 4, minimumLeft = 0) {
  const measured = items.map(item => ({ ...item, width: Math.max(0, Math.min(160, viewportWidth - minimumLeft, Math.ceil(measure(item.name)))) }))
    .sort((a, b) => a.x - b.x || a.uid.localeCompare(b.uid))
  const shifts = [0]
  for (let shift = Math.max(1, step); shift <= maxShift; shift += Math.max(1, step)) shifts.push(shift, -shift)
  function place(ordered: typeof measured) {
    const labels: EventLabelPlacement[] = []; const overflow: EventLabel[] = []
    for (const item of ordered) {
      function overlapScore(shift: number) {
        const left = item.x + shift - item.width / 2; const right = left + item.width
        if (left < minimumLeft || right > viewportWidth) return Infinity
        let total = 0
        for (const label of labels) {
          const otherLeft = label.x + label.offsetX - label.width / 2
          const overlap = Math.max(0, Math.min(right, otherLeft + label.width) - Math.max(left, otherLeft))
          if (overlap > Math.min(item.width, label.width) / 3) return Infinity
          total += overlap
        }
        return total
      }
      let offsetX: number | undefined
      if (item.width) {
        // At a viewport edge, shift the badge before considering overlaps.
        const base = Math.max(minimumLeft + item.width / 2, Math.min(item.x, viewportWidth - item.width / 2)) - item.x
        if (overlapScore(base) < Infinity) offsetX = base
        else {
          let best = Infinity
          for (const shift of shifts.slice(1)) {
            const offset = base + shift
            const score = overlapScore(offset)
            if (score < best) { best = score; offsetX = offset }
          }
        }
      }
      if (offsetX === undefined) overflow.push(item)
      else labels.push({ ...item, offsetX })
    }
    return { labels, overflow, rows: 1 }
  }
  const normal = place(measured)
  if (!normal.overflow.length || !selectedUid) return normal
  return place([...measured].sort((a, b) => Number(b.uid === selectedUid) - Number(a.uid === selectedUid)))
}
