"""OpenBCI FFT Plot amplitude, independent of screen gain and recording."""

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import numpy as np

SpectrumSource = Literal["raw", "filtered"]


def fft_window_size(rate: int) -> int:
    return {500: 512, 1000: 1024, 1600: 2048}.get(rate, 256)


@dataclass(frozen=True, slots=True)
class SpectrumWindow:
    """Plan a trailing FFT window within one continuous span of samples."""

    end_sample: int
    size: int
    continuity_start: int

    @property
    def start(self) -> int:
        return max(self.end_sample - self.size, self.continuity_start)

    @property
    def ready(self) -> bool:
        return self.end_sample - self.start >= self.size

    def filter_history(self, capacity: int) -> int | None:
        """Limit history after a break until it fills the existing filter workspace."""
        history = self.end_sample - self.continuity_start
        return history if self.continuity_start and history < capacity else None


@lru_cache(maxsize=4)
def _hamming(size: int) -> np.ndarray:
    return np.hamming(size)


def amplitude_spectrum(eeg, size: int) -> list[list[float]] | None:
    samples = np.asarray(eeg, dtype=np.float64)
    if samples.ndim != 2 or samples.shape[1] < size:
        return None
    tail = samples[:, -size:]
    centered = tail - tail.mean(axis=1, keepdims=True)
    amplitudes = np.abs(np.fft.rfft(centered * _hamming(size), axis=1)) / size
    amplitudes[:, 1:-1] *= 2
    # Four decimals preserve the plot's 0.01 µV smoothing floor while
    # keeping the regularly published arrays compact.
    return amplitudes.round(4).tolist()


class SpectrumTail:
    """Keep at most one FFT window of continuous, original samples."""

    def __init__(self, size: int, channels: int):
        self.size = size
        self.samples = np.empty((channels, 0))
        self.end = 0

    def append(self, eeg, first: int, count: int, gaps) -> None:
        end = first + count
        last_gap = max(
            (index for gap in gaps if type(index := gap.get("sample_index")) is int),
            default=-1,
        )
        start = SpectrumWindow(end, self.size, max(first, last_gap)).start
        tail = np.asarray([channel[start - first:] for channel in eeg], dtype=np.float64)
        if first == self.end and last_gap < first and start == first:
            keep = self.size - tail.shape[1]
            if keep > 0:
                tail = np.concatenate((self.samples[:, -keep:], tail), axis=1)
        self.samples = tail
        self.end = end
