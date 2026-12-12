import { ref } from 'vue'

export interface LogTimeRange {
  from: string
  to: string
}

const MINUTE_MS = 60_000
const DAY_MINUTES = 24 * 60
const MAX_RANGE_MINUTES = 15 * DAY_MINUTES
export const LOG_TIME_RANGE_ERROR = '请选择有效的起止时间，范围最长为 15 天。'

export function recentLogRange(minutes = DAY_MINUTES): LogTimeRange {
  const now = Date.now()
  return { from: new Date(now - MINUTE_MS * minutes).toISOString(), to: new Date(now).toISOString() }
}

export function useLogTimeRange() {
  const preset = ref<'day' | 'week' | 'minutes' | 'custom'>('day')
  const minutes = ref<number | null>(null)
  const start = ref<Date | null>(null), end = ref<Date | null>(null)
  const error = ref('')

  function selectPreset(applied: LogTimeRange) {
    error.value = ''
    if (preset.value === 'custom') {
      start.value = new Date(applied.from)
      end.value = new Date(applied.to)
    }
  }

  // Resolve relative windows at the time the operator submits the action.
  function resolve(): LogTimeRange | undefined {
    error.value = ''
    if (preset.value === 'minutes') {
      const count = minutes.value
      if (count === null || !Number.isInteger(count) || count < 1 || count > MAX_RANGE_MINUTES) {
        error.value = `请输入 1 至 ${MAX_RANGE_MINUTES} 的整数分钟数。`
        return
      }
      return recentLogRange(count)
    }
    if (preset.value === 'custom') {
      const from = start.value, to = end.value
      const length = from && to ? to.getTime() - from.getTime() : NaN
      if (!from || !to || !(length > 0 && length <= MAX_RANGE_MINUTES * MINUTE_MS)) {
        error.value = LOG_TIME_RANGE_ERROR
        return
      }
      return { from: from.toISOString(), to: to.toISOString() }
    }
    return recentLogRange((preset.value === 'week' ? 7 : 1) * DAY_MINUTES)
  }

  function reset() {
    preset.value = 'day'
    minutes.value = null
    start.value = end.value = null
    error.value = ''
  }

  return { preset, minutes, start, end, error, resolve, selectPreset, reset }
}
