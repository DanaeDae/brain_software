"""Portable Welch PSD adapted from the supplied portable_welch_psd/auto_psd.py.

Keep the reference's sample-grid rules and volt units. Re-read channel groups
instead of retaining a whole multichannel recording, and never write signal
scratch files. The caller owns record integrity, authorization and cancellation.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import mne
import numpy as np
from scipy import signal

FLAT_UV = 0.5
MAX_CALIBRATION_BLOCKS = 256


def check_cancelled(cancelled):
    if cancelled():
        raise ValueError("报告分析已取消")


def filter_continuous(data_uv, names, rate, unavailable, cancelled):
    """Filter copies in volts, independently on each finite acquisition span."""
    data = np.array(data_uv, dtype=np.float64, order="C", copy=True) * 1e-6
    edges = np.flatnonzero(np.diff(np.r_[False, ~unavailable, False]))
    info = mne.create_info(list(names), rate, "eeg")
    for start, stop in edges.reshape(-1, 2):
        check_cancelled(cancelled)
        raw = mne.io.RawArray(data[:, start:stop], info, copy="info", verbose=False)
        # Match preprocessing.py: notch first, then highpass; MNE IIR defaults.
        raw.notch_filter([50], method="iir", verbose=False)
        raw.filter(0.1, None, method="iir", verbose=False)
        if not np.isfinite(data[:, start:stop]).all():
            raise ValueError("滤波后包含无效样本")
    return data


def fit_threshold(calibration, names, rate, cancelled):
    from autoreject import get_rejection_threshold

    check_cancelled(cancelled)
    epochs = mne.EpochsArray(
        calibration, mne.create_info(list(names), rate, "eeg"), baseline=None, verbose=False,
    )
    # A fixed seed makes repeated reports on an immutable record reproducible.
    threshold = get_rejection_threshold(
        epochs, ch_types="eeg", cv=min(5, len(calibration)), random_state=0, verbose=False,
    )["eeg"]
    check_cancelled(cancelled)
    if not np.isfinite(threshold) or threshold <= 0:
        raise ValueError("AutoReject 未得到有效 EEG 峰峰值阈值")
    return float(threshold * 1e6)


@dataclass
class WelchResult:
    frequencies: np.ndarray
    power_uv2_hz: np.ndarray
    threshold_uv: float
    calibration_starts: np.ndarray
    cv: int
    bad: np.ndarray
    starts: np.ndarray
    stops: np.ndarray
    complete: np.ndarray
    overlap: np.ndarray
    used: np.ndarray
    window_points: int
    step: int


def compute_welch(
    read_channels: Callable[[int, int], np.ndarray],
    rate: int,
    names: Sequence[str],
    *,
    sample_count: int,
    channels_per_batch: int,
    analysis_slice: slice = slice(None),
    boundaries: Sequence[int] = (),
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[float], None] = lambda _: None,
) -> WelchResult:
    """Learn one session threshold; accept only complete, zero-bad-sample windows."""
    check_cancelled(cancelled)
    count = len(names)
    if not 160 < rate <= 1000 or not 1 <= count <= 32 or len(set(names)) != count:
        raise ValueError("采样率或分析通道无效")
    begin, end, stride = analysis_slice.indices(sample_count)
    step, block = round(2 * rate), round(rate)
    width = 2 * step
    if stride != 1 or end - begin < width:
        raise ValueError("分析时长不足一个完整的 4 秒窗口")
    groups = [(i, min(count, i + max(1, channels_per_batch)))
              for i in range(0, count, max(1, channels_per_batch))]
    unavailable = np.zeros(sample_count, dtype=bool)
    for index in boundaries:
        if not 0 <= index <= sample_count:
            raise ValueError("采集断点位置无效")
        # Internal records pack samples around pauses/gaps. Treat the boundary
        # sample like the reference's zero-duration BAD acquisition annotation.
        if index < sample_count:
            unavailable[index] = True

    def read(first, last):
        check_cancelled(cancelled)
        values = np.asarray(read_channels(first, last), dtype=np.float64)
        if values.shape != (last - first, sample_count):
            raise ValueError("原始记录样本维度不一致")
        return values

    # Share missing-sample boundaries across every channel before filtering.
    for first, last in groups:
        values = read(first, last)
        unavailable |= ~np.isfinite(values).all(axis=0)
        del values
        progress(0.1 * last / count)
    edges = np.flatnonzero(np.diff(np.r_[False, ~unavailable, False]))
    for start, stop in edges.reshape(-1, 2):
        if stop - start < 2:
            unavailable[start:stop] = True

    def prepared(first, last):
        return filter_continuous(
            read(first, last), names[first:last], rate, unavailable, cancelled,
        )

    full_blocks = sample_count // block
    ptp = np.zeros((count, full_blocks))
    valid_blocks = np.array([
        not unavailable[i * block:(i + 1) * block].any() for i in range(full_blocks)
    ])
    for first, last in groups:
        data = prepared(first, last)
        for i in np.flatnonzero(valid_blocks):
            check_cancelled(cancelled)
            ptp[first:last, i] = np.ptp(data[:, i * block:(i + 1) * block], axis=1) * 1e6
        del data
        progress(0.1 + 0.25 * last / count)

    eligible = np.flatnonzero(valid_blocks & (ptp.min(axis=0) > FLAT_UV))
    if not len(eligible):
        raise ValueError("没有有效窗口：完整的 1 秒块均包含缺样或平坦通道")
    if len(eligible) < 2:
        raise ValueError("AutoReject 校准至少需要两个完整、非平坦的 1 秒块")
    chosen = eligible[np.linspace(
        0, len(eligible) - 1, min(MAX_CALIBRATION_BLOCKS, len(eligible)), dtype=int,
    )]
    calibration = np.empty((len(chosen), count, block))
    for first, last in groups:
        data = prepared(first, last)
        for i, block_index in enumerate(chosen):
            calibration[i, first:last] = data[:, block_index * block:(block_index + 1) * block]
        del data
        progress(0.35 + 0.15 * last / count)
    threshold = fit_threshold(calibration, names, rate, cancelled)
    del calibration
    progress(0.6)

    bad_blocks = ~valid_blocks | (ptp.max(axis=0) > threshold) | (ptp.min(axis=0) <= FLAT_UV)
    bad = np.ones(sample_count, dtype=bool)  # A final incomplete QC block stays bad.
    bad[:full_blocks * block] = np.repeat(bad_blocks, block)
    del ptp
    # The lattice stays anchored at record sample zero, including subrange requests.
    starts = np.arange(((begin + step - 1) // step) * step, end, step)
    stops = np.minimum(starts + width, end)
    complete = stops - starts == width
    cumulative = np.r_[0, np.cumsum(bad, dtype=np.int64)]
    overlap = cumulative[stops] - cumulative[starts]
    used = complete & (overlap == 0)
    del cumulative
    if not used.any():
        raise ValueError("没有有效窗口：完整的 4 秒窗均与自动坏段重叠")
    taper = signal.windows.hamming(width, sym=False)
    power = np.zeros((count, width // 2 + 1))
    for first, last in groups:
        data = prepared(first, last)
        for start in starts[used]:
            check_cancelled(cancelled)
            frequencies, periodogram = signal.periodogram(
                data[:, start:start + width], fs=rate, window=taper, nfft=width,
                detrend="constant", scaling="density",
            )
            power[first:last] += periodogram
        del data
        progress(0.6 + 0.4 * last / count)
    power *= 1e12 / int(used.sum())
    if not np.isfinite(power).all():
        raise ValueError("频谱计算结果无效")
    return WelchResult(
        frequencies, power, threshold, chosen * block, min(5, len(chosen)), bad,
        starts, stops, complete, overlap, used, width, step,
    )
