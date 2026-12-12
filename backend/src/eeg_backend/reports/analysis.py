"""Report statistics over the portable AutoReject / Welch analysis pipeline."""

from collections.abc import Callable, Sequence

import numpy as np

from eeg_backend.domain.settings import MONTAGE_ELECTRODES
from eeg_backend.reports.welch import FLAT_UV, compute_welch

# The EEG_Report reference integrates half-open bands and normalizes to [0.5, 80) Hz.
BANDS = (
    ("δ", 0.5, 4),
    ("θ", 4, 8),
    ("α", 8, 13),
    ("β", 13, 30),
    ("γ", 30, 80),
)
REGIONS = (
    ("前额区", "AFz Fpz Fp1 Fp2 Fz F3 F4 F7 F8"),
    ("颞区", "T7 T8 FT7 FT8 TP7 TP8"),
    ("中央区", "Cz C3 C4 FCz FC3 FC4 CPz CP3 CP4"),
    ("顶枕区", "Pz P3 P4 P7 P8 Oz O1 O2"),
)
MIN_USABLE_POWER_UV2 = 1e-12


def _mean(values: np.ndarray) -> float | None:
    available = values[np.isfinite(values)]
    return float(available.mean()) if available.size else None


def _statistics(
    frequencies: np.ndarray, power: np.ndarray, channels: Sequence[str]
) -> tuple[list[dict], list[dict], dict]:
    bin_width = frequencies[1] - frequencies[0]
    absolute = np.column_stack([
        power[:, (frequencies >= low) & (frequencies < high)].sum(axis=1) * bin_width
        for _, low, high in BANDS
    ])
    total = absolute.sum(axis=1)
    relative = np.full_like(absolute, np.nan)
    np.divide(
        absolute, total[:, None], out=relative,
        where=total[:, None] > MIN_USABLE_POWER_UV2,
    )
    relative *= 100
    beta = absolute[:, 3]
    # A beta band at the rounding-noise floor cannot support a stable ratio.
    stable_beta = beta > np.maximum(MIN_USABLE_POWER_UV2, np.finfo(np.float64).eps * total)
    ratios = np.full((len(channels), 2), np.nan)
    np.divide(absolute[:, [1, 2]], beta[:, None], out=ratios, where=stable_beta[:, None])

    summary = [
        {"label": label, "range": f"{low:g}–{high:g}",
         "absolute": _mean(absolute[:, i]), "relative": _mean(relative[:, i])}
        for i, (label, low, high) in enumerate(BANDS)
    ]
    for i, (label, bounds) in enumerate((("θ/β", "4–8 / 13–30"), ("α/β", "8–13 / 13–30"))):
        summary.append({"label": label, "range": bounds,
                        "absolute": _mean(ratios[:, i]), "relative": None})
    regions = []
    for label, electrodes in REGIONS:
        names = set(electrodes.split())
        indices = [i for i, channel in enumerate(channels) if channel in names]
        regions.append({
            "label": label,
            "powers": [_mean(absolute[indices, i]) for i in range(len(BANDS))],
            "theta_beta": _mean(ratios[indices, 0]),
            "alpha_beta": _mean(ratios[indices, 1]),
        })
    channel_power = {
        name: [float(value) if np.isfinite(value) else None for value in relative[i]]
        for i, name in enumerate(channels)
    }
    return summary, regions, channel_power


def analyze(
    samples: np.ndarray,
    sample_rate: int,
    channel_names: Sequence[str],
    options: dict,
    cancelled: Callable[[], bool] = lambda: False,
    *,
    analysis_slice: slice = slice(None),
) -> dict:
    """Adapt channel-major microvolt samples without mutating the caller's data."""
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 2 or samples.shape[0] != len(channel_names):
        raise ValueError("采样率或分析通道无效")
    return analyze_batches(
        lambda first, end: samples[first:end], sample_rate, channel_names, options, cancelled,
        sample_count=samples.shape[1], channels_per_batch=samples.shape[0],
        analysis_slice=analysis_slice,
    )


def analyze_batches(
    read_channels: Callable[[int, int], np.ndarray],
    sample_rate: int,
    channel_names: Sequence[str],
    options: dict,
    cancelled: Callable[[], bool],
    *,
    sample_count: int,
    channels_per_batch: int,
    analysis_slice: slice = slice(None),
    progress: Callable[[float], None] = lambda _: None,
) -> dict:
    """Preserve the report contract; replace only preprocessing/QC/PSD semantics."""
    if options.get("window_seconds", 4) != 4 or options.get("overlap_percent", 50) != 50:
        raise ValueError("频谱分析固定使用 4 秒窗和 50% 重叠")
    result = compute_welch(
        read_channels, sample_rate, channel_names, sample_count=sample_count,
        channels_per_batch=channels_per_batch, analysis_slice=analysis_slice,
        boundaries=options.get("boundaries", ()), cancelled=cancelled, progress=progress,
    )
    frequencies, power = result.frequencies, result.power_uv2_hz
    summary, regions, channel_power = _statistics(frequencies, power, channel_names)
    first, end, _ = analysis_slice.indices(sample_count)
    complete, kept = int(result.complete.sum()), int(result.used.sum())
    rejected = complete - kept
    displayed = frequencies <= 80
    return {
        "parameters": [
            ["采样率", f"{sample_rate} Hz"],
            ["高通滤波", "0.1 Hz"],
            ["低通滤波", "关闭"],
            ["工频陷波", "50 Hz"],
            ["导联系统", "10-10" if all(
                name in MONTAGE_ELECTRODES for name in channel_names
            ) else "记录通道（未映射标准电极）"],
            ["分析通道", f"{len(channel_names)} 通道"],
            ["分析区间", f"{first / sample_rate:g}–{end / sample_rate:g} s"],
            ["分析时长", f"{(end - first) / sample_rate:g} s"],
            ["FFT 点数", str(result.window_points)],
            ["窗函数", "周期汉明窗"],
            ["窗口长度", f"4 s（{result.window_points} 点）"],
            ["滑动步长", f"{result.step} 点"],
            ["重叠率", "50%"],
            ["伪迹阈值", f"峰峰值 > {result.threshold_uv:.6g} µV"],
            ["平坦阈值", f"峰峰值 ≤ {FLAT_UV:g} µV"],
            ["阈值校准", f"{len(result.calibration_starts)} 个 1 秒块 / {result.cv} 折"],
            ["有效 / 剔除窗口", f"{kept} / {rejected}"],
            ["剔除窗比例", f"{rejected / complete:.1%}"],
            ["分析频段", "δ/θ/α/β/γ（0.5–80 Hz）"],
            ["基线校正", "逐窗去均值"],
        ],
        "summary": summary,
        "regions": regions,
        "spectra": {
            "frequencies": frequencies[displayed].tolist(),
            "channels": {
                name: power[i, displayed].tolist() for i, name in enumerate(channel_names)
            },
        },
        "channel_power": channel_power,
        "quality": {
            "method": "autoreject", "peak_to_peak_uv": result.threshold_uv,
            "flat_uv": FLAT_UV, "calibration_blocks": len(result.calibration_starts),
            "calibration_cv": result.cv, "complete_windows": complete,
            "used_windows": kept, "rejected_complete_windows": rejected,
            "incomplete_windows": int((~result.complete).sum()),
        },
    }
