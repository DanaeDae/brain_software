export const LIVE_PREVIEW_DELAY_MS = 200

/** Advance only through available samples, refilling the reserve after a stall. */
export class LivePreviewClock {
  private position?: number
  private previousTime = 0
  private buffered = false

  get running() { return this.buffered }

  suspend() { this.buffered = false }

  advance(now: number, rate: number, first: number, end: number) {
    const reserve = Math.ceil(rate * LIVE_PREVIEW_DELAY_MS / 1000)
    const elapsed = Math.max(0, now - this.previousTime)
    this.previousTime = now
    // A burst after a stalled preview can advance the input by seconds while
    // its window still contains the old position. Rejoin with one reserve of
    // samples so the displayed timeline and confirmed markers stay current.
    if (this.position === undefined || this.position < first || end - this.position > 2 * reserve) {
      this.position = Math.max(first, end - reserve)
      this.buffered = false
    }
    if (this.buffered) {
      this.position = Math.min(end, this.position + elapsed * rate / 1000)
      if (this.position >= end) this.buffered = false
    } else if (end - this.position >= reserve) {
      this.buffered = true
    }
    return this.position
  }
}
