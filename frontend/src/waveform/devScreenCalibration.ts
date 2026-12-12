interface DisplayGeometry {
  x: number
  y: number
  width: number
  height: number
  widthMm: number
  heightMm: number
  scale: number
}

let displays: DisplayGeometry[] = []
let pending: Promise<boolean> | undefined

function isDisplayGeometry(value: unknown): value is DisplayGeometry {
  if (!value || typeof value !== 'object') return false
  const { x, y, width, height, widthMm, heightMm, scale } = value as Partial<DisplayGeometry>
  return Number.isFinite(x) && Number.isFinite(y) &&
    [width, height, widthMm, heightMm, scale].every(number => Number.isFinite(number) && number! > 0)
}

export function loadDevDisplayGeometry() {
  if (!pending) {
    pending = fetch('/__eeg_dev/display-geometry', { cache: 'no-store' })
      .then(async response => {
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return false
        const data: unknown = await response.json()
        if (!Array.isArray(data)) return false
        const next = data.filter(isDisplayGeometry)
        if (JSON.stringify(next) === JSON.stringify(displays)) return false
        displays = next
        return true
      })
      .catch(() => false)
      .finally(() => { pending = undefined })
  }
  return pending
}

export function readDevDisplayScale(context: string) {
  if (!displays.length) return null
  try {
    const [width, height, x, y, dpr] = JSON.parse(context) as number[]
    const matches = displays.filter(display =>
      display.width === width && display.height === height &&
      x >= display.x && x < display.x + width && y >= display.y && y < display.y + height)
    if (matches.length !== 1) return null
    const display = matches[0]!
    const zoom = dpr / display.scale * (window.visualViewport?.scale ?? 1)
    return {
      horizontal: display.width / display.widthMm / zoom,
      vertical: display.height / display.heightMm / zoom,
    }
  } catch {
    return null
  }
}
