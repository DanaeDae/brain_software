# Realtime acquisition event markers

The workstation event menu inserts one named event per click during active recording. BrainFlow determines the sample position. The live waveform reuses the existing colored marker projection and updates when the sample arrives. The original sample index and event snapshot are stored with the raw recording. The completed examination receives a versioned marker in the same transaction as the examination, so the existing playback editor can move or delete it.

- [x] Test named event insertion, snapshot persistence and playback editing through the API. Preserve the numeric marker request.
- [x] Carry the resolved event snapshot through the existing acquisition worker and publish its confirmed sample index. Deduplicate retried request IDs and retain markers independently of dropped waveform previews.
- [x] Use the event library and existing marker geometry in the live window. Verify single-click marking, waveform continuity, playback, and error feedback.
- [x] Run focused backend and browser regressions, the frontend build and desktop checks. Verify the local preview.
