"""OpenBCI-compatible display filtering for acquisition and playback."""

import struct
from typing import Self

import numpy as np
from brainflow.data_filter import DataFilter, FilterTypes, NoiseTypes

from eeg_backend.domain.acquisition import DEFAULT_BANDPASS_ORDER, PreviewFilterSettings

DISPLAY_SECONDS = 20
PROCESSING_SECONDS = DISPLAY_SECONDS + 2


def apply_capture_filters(
    channel: np.ndarray, rate: int, settings: PreviewFilterSettings,
) -> None:
    """Apply the saved capture filter chain in-place to one contiguous channel."""
    if settings.notch == "narrow50":
        DataFilter.perform_bandstop(channel, rate, 48, 52, 4, FilterTypes.BUTTERWORTH, 1.0)
    low, high = settings.low_hz, settings.high_hz
    order = settings.bandpass_order or DEFAULT_BANDPASS_ORDER
    # Replay the same cutoff configuration for live previews, playback and reports.
    if low is not None and high is not None:
        DataFilter.perform_bandpass(
            channel, rate, low, high, order, FilterTypes.BUTTERWORTH, 1.0,
        )
    elif low is not None:
        DataFilter.perform_highpass(channel, rate, low, order, FilterTypes.BUTTERWORTH, 1.0)
    elif high is not None:
        DataFilter.perform_lowpass(channel, rate, high, order, FilterTypes.BUTTERWORTH, 1.0)
    if settings.notch == "power50":
        DataFilter.remove_environmental_noise(channel, rate, NoiseTypes.FIFTY)


def active_preview_filter_settings(snapshot: dict) -> PreviewFilterSettings | None:
    config = snapshot.get("preview_filters")
    if config is None:
        return None
    settings = PreviewFilterSettings.model_validate(config)
    if settings.low_hz is None and settings.high_hz is None and settings.notch == "off":
        return None
    return settings


def validate_preview_filter_rate(settings: PreviewFilterSettings, sample_rate: int) -> None:
    highest = max(settings.low_hz or 0, settings.high_hz or 0, 52 if settings.notch != "off" else 0)
    if highest >= sample_rate / 2:
        raise ValueError("滤波频率须低于实际采样频率的一半")


class PreviewFilter:
    @classmethod
    def from_snapshot(cls, snapshot: dict, sample_rate: int, channel_count: int) -> Self | None:
        settings = active_preview_filter_settings(snapshot)
        if settings is None:
            return None
        return cls(settings, sample_rate, channel_count)

    def __init__(self, settings: PreviewFilterSettings, sample_rate: int, channel_count: int):
        validate_preview_filter_rate(settings, sample_rate)

        self.settings = settings
        self.sample_rate = sample_rate
        self._capacity = PROCESSING_SECONDS * sample_rate
        self._visible = DISPLAY_SECONDS * sample_rate
        self._size = self._offset = 0
        self._raw = np.zeros((channel_count, self._capacity), dtype=np.float32)
        self._workspace = np.empty(self._raw.shape, dtype=np.float64)

    def reset(self) -> None:
        self._size = self._offset = 0
        self._raw.fill(0)

    def append(self, eeg: list[list[float]] | np.ndarray) -> None:
        # The reference GUI stores incoming values as floats before converting for BrainFlow.
        samples = np.asarray(eeg, dtype=np.float32)[:, -self._capacity:]
        count = samples.shape[1]
        first = min(count, self._capacity - self._offset)
        self._raw[:, self._offset:self._offset + first] = samples[:, :first]
        self._raw[:, :count - first] = samples[:, first:]
        self._offset = (self._offset + count) % self._capacity
        self._size = min(self._size + count, self._capacity)

    def _copy_history(self, destination: np.ndarray) -> None:
        # In chronological order, the initial empty portion is zero-filled on the left.
        split = self._capacity - self._offset
        destination[:, :split] = self._raw[:, self._offset:]
        destination[:, split:] = self._raw[:, :self._offset]

    def snapshot(self) -> tuple[np.ndarray, int]:
        """Capture a stable history while acquisition continues to append to the ring."""
        samples = np.empty_like(self._raw)
        self._copy_history(samples)
        return samples, self._size

    def window(
        self, *, history_samples: int | None = None, snapshot: tuple[np.ndarray, int] | None = None,
    ) -> np.ndarray:
        if snapshot is None:
            self._copy_history(self._workspace)
            size = self._size
        else:
            samples, size = snapshot
            np.copyto(self._workspace, samples)
        if history_samples is not None:
            size = min(size, history_samples)
            self._workspace[:, :self._capacity - size] = 0

        for channel in self._workspace:
            apply_capture_filters(channel, self.sample_rate, self.settings)

        # The GUI also converts the result back to floats for plotting.
        begin = self._capacity - min(self._visible, size)
        return self._workspace[:, begin:].astype("<f4")

    def frame(self, end_sample: int, *, window: np.ndarray | None = None) -> bytes:
        if window is None:
            window = self.window()
        channels, count = window.shape
        return struct.pack("<QII", end_sample - count, count, channels) + window.tobytes()
