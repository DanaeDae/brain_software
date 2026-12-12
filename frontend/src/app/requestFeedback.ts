import { ApiError } from '../api/client'
import { AppMessage } from '../components/common/AppMessage'

export function hasGlobalRequestFeedback(cause: unknown): boolean {
  return cause instanceof ApiError && cause.globallyNotified
}

export function showRequestFailure(cause: unknown, message: string, type: 'error' | 'warning' = 'error'): string {
  if (!hasGlobalRequestFeedback(cause)) AppMessage(type, message)
  return message
}
