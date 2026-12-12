import design from '../../design-tokens.json'

// Oklab conversion: Björn Ottosson (public-domain/MIT reference implementation).
// https://bottosson.github.io/posts/oklab/ — business data colors, not new UI tokens.
type Lab = [number, number, number]
function normalize(value: string): string | null {
  const hex = value.trim().toUpperCase()
  if (/^#[0-9A-F]{6}$/.test(hex)) return hex
  if (/^#[0-9A-F]{3}$/.test(hex)) return '#' + [...hex.slice(1)].map(c => c + c).join('')
  return null
}
function linear(hex: string) {
  return [1, 3, 5].map(i => {
    const value = parseInt(hex.slice(i, i + 2), 16) / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
}
export function colorContrast(value: string): number {
  const hex = normalize(value)
  if (!hex) return 0
  const [r, g, b] = linear(hex) as [number, number, number]
  return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)
}
const labs = new Map<string, Lab>()
function lab(hex: string): Lab {
  const cached = labs.get(hex)
  if (cached) return cached
  const [r, g, b] = linear(hex) as [number, number, number]
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  const value: Lab = [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s]
  labs.set(hex, value); return value
}
function fromLch(lightness: number, chroma: number, hue: number): string | null {
  const a = chroma * Math.cos(hue * Math.PI / 180); const b = chroma * Math.sin(hue * Math.PI / 180)
  const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3
  const channels = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s]
  if (channels.some(v => v < 0 || v > 1)) return null
  return '#' + channels.map(v => Math.round(255 * (v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055)).toString(16).padStart(2, '0')).join('').toUpperCase()
}
let palette: string[] | undefined
function candidates(expanded = false) {
  if (palette && !expanded) return palette
  const colors = new Set(Object.entries(design.tokens).filter(([name]) => name.startsWith('color-channel-')).map(([, token]) => token.value))
  const step = expanded ? 2 : 4
  for (let light = 38; light <= 66; light += step) {
    for (let chroma = 8; chroma <= 28; chroma += step) {
      for (let hue = 0; hue < 360; hue += expanded ? 5 : 10) {
        const hex = fromLch(light / 100, chroma / 100, hue)
        if (hex) colors.add(hex)
      }
    }
  }
  const result = [...colors].filter(hex => colorContrast(hex) >= 4.5).sort()
  if (!expanded) palette = result
  return result
}
export function nextEventColor(values: Iterable<string>): string {
  const used = new Set([...values].map(normalize).filter((v): v is string => Boolean(v)))
  if (!used.size) return design.tokens['color-channel-01'].value
  const existing = [...used].map(lab)
  function choose(pool: string[]) {
    let best: string | undefined; let score = -1
    for (const hex of pool) {
      if (used.has(hex)) continue
      const value = lab(hex)
      let nearest = Infinity
      for (const other of existing) {
        nearest = Math.min(nearest, (value[0] - other[0]) ** 2 + (value[1] - other[1]) ** 2 + (value[2] - other[2]) ** 2)
        if (nearest <= score) break
      }
      if (nearest > score) { best = hex; score = nearest }
    }
    return best
  }
  const selected = choose(candidates()) || choose(candidates(true))
  if (selected) return selected
  // Finite deterministic fallback if an exceptionally large library exhausts the grids.
  for (let value = 0; value <= 0xFFFFFF; value++) {
    const hex = '#' + value.toString(16).padStart(6, '0').toUpperCase()
    if (!used.has(hex) && colorContrast(hex) >= 4.5) return hex
  }
  throw new Error('没有可用的不重复颜色，请调整已有颜色')
}
