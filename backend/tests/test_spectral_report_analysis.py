"""Numerical and sample-boundary checks for the portable report replacement."""

import json

import mne
import numpy as np
import pytest

from eeg_backend.reports import welch
from eeg_backend.reports.analysis import _statistics, analyze, analyze_batches

OPTIONS = {"window_seconds": 4, "overlap_percent": 50}


def signal(fs=250, seconds=20, channels=2):
    t = np.arange(int(fs * seconds)) / fs
    rng = np.random.default_rng(12)
    return np.array([
        (20 + i * 10) * np.sin(2 * np.pi * (10 + i * 10) * t)
        + rng.normal(0, 0.3, len(t)) for i in range(channels)
    ])


@pytest.mark.parametrize("fs", [250, 500, 1000])
def test_periodic_hamming_density_matches_independent_numpy_dft(fs, monkeypatch):
    monkeypatch.setattr(welch, "fit_threshold", lambda *args: 1000)
    data = signal(fs)
    before = data.copy()
    actual = analyze(data, fs, ["Fp1", "Cz"], OPTIONS)
    np.testing.assert_array_equal(data, before)
    # Independent whole-record preprocessing and explicit DFT density scaling.
    raw = mne.io.RawArray(data * 1e-6, mne.create_info(["Fp1", "Cz"], fs, "eeg"), verbose=False)
    raw.notch_filter([50], method="iir", verbose=False)
    raw.filter(0.1, None, method="iir", verbose=False)
    filtered = raw.get_data()
    width = 4 * fs
    window = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(width) / width)
    expected = []
    for start in range(0, data.shape[1] - width + 1, 2 * fs):
        epoch = filtered[:, start:start + width]
        centered = epoch - epoch.mean(axis=1, keepdims=True)
        density = abs(np.fft.rfft(centered * window)) ** 2 / (fs * (window**2).sum())
        density[:, 1:-1] *= 2
        expected.append(density)
    frequencies = np.fft.rfftfreq(width, 1 / fs)
    expected = np.mean(expected, axis=0)[:, frequencies <= 80] * 1e12
    np.testing.assert_allclose(list(actual["spectra"]["channels"].values()), expected, rtol=1e-10)
    parameters = dict(actual["parameters"])
    assert parameters["窗函数"] == "周期汉明窗"
    assert parameters["FFT 点数"] == str(4 * fs)
    assert parameters["有效 / 剔除窗口"] == "9 / 0"
    assert actual["spectra"]["frequencies"][1] == 0.25
    assert actual["summary"][2]["absolute"] == pytest.approx(100, rel=0.02)
    json.dumps(actual, allow_nan=False)


def test_global_threshold_is_fitted_on_at_most_256_nonflat_blocks(monkeypatch):
    import autoreject

    observed = []
    original = autoreject.get_rejection_threshold

    def capture(epochs, **kwargs):
        observed.append((epochs.get_data().shape, kwargs))
        return original(epochs, **kwargs)

    monkeypatch.setattr(autoreject, "get_rejection_threshold", capture)
    result = analyze(signal(seconds=270), 250, ["Fp1", "Cz"], OPTIONS)
    assert observed[0][0] == (256, 2, 250)
    assert observed[0][1] == {"ch_types": "eeg", "cv": 5, "random_state": 0, "verbose": False}
    assert result["quality"]["peak_to_peak_uv"] > 0.5
    assert result["quality"]["used_windows"] > 0


def identity_filter(data, *_):
    return data.copy() * 1e-6


def test_qc_ptp_boundaries_flat_channels_and_zero_sample_overlap(monkeypatch):
    monkeypatch.setattr(welch, "filter_continuous", identity_filter)
    monkeypatch.setattr(welch, "fit_threshold", lambda *args: 100)
    data = np.tile([-20.0, 20], (2, 1500))
    data[0, 500:750] = np.tile([-50.0, 50], 125)  # PTP == upper limit is retained.
    data[1, 1250] = 81  # PTP 101: reject second 5.
    data[1, 1750:2000] = np.tile([-0.25, 0.25], 125)  # PTP == flat limit is rejected.
    result = welch.compute_welch(
        lambda a, b: data[a:b], 250, ["Fp1", "Cz"],
        sample_count=3000, channels_per_batch=1,
    )
    assert result.starts[result.used].tolist() == [0, 2000]
    assert not result.bad[500:750].any()
    assert result.bad[1250:1500].all()
    assert result.bad[1750:2000].all()
    assert np.all(result.overlap[result.used] == 0)
    assert np.all(result.stops[result.used] - result.starts[result.used] == 1000)
    assert result.complete.tolist() == [True, True, True, True, True, False]


def test_channel_batching_preserves_session_threshold_and_psd():
    data = signal(seconds=30, channels=3)
    names = ["Fp1", "Cz", "Oz"]
    full = analyze(data, 250, names, OPTIONS)
    batched = analyze_batches(
        lambda a, b: data[a:b], 250, names, OPTIONS, lambda: False,
        sample_count=data.shape[1], channels_per_batch=1,
    )
    assert full["quality"] == batched["quality"]
    np.testing.assert_allclose(
        list(full["spectra"]["channels"].values()),
        list(batched["spectra"]["channels"].values()), rtol=1e-10,
    )


def test_subrange_uses_session_calibration_and_record_anchored_windows(monkeypatch):
    calibrations = []

    def threshold(samples, *_):
        calibrations.append(samples.shape)
        return 1000

    monkeypatch.setattr(welch, "fit_threshold", threshold)
    data = signal(seconds=20)
    result = welch.compute_welch(
        lambda a, b: data[a:b], 250, ["Fp1", "Cz"],
        sample_count=5000, channels_per_batch=1, analysis_slice=slice(250, 2750),
    )
    assert calibrations == [(20, 2, 250)]
    assert result.starts[result.used].tolist() == [500, 1000, 1500]


def test_boundaries_and_nonfinite_samples_split_filters_and_exclude_windows(monkeypatch):
    monkeypatch.setattr(welch, "fit_threshold", lambda *args: 1000)
    data = signal(seconds=20)
    data[1, 2500] = np.nan
    result = welch.compute_welch(
        lambda a, b: data[a:b], 250, ["Fp1", "Cz"], sample_count=5000,
        channels_per_batch=1, boundaries=[1250],
    )
    assert result.bad[1250:1500].all() and result.bad[2500:2750].all()
    assert np.isfinite(result.power_uv2_hz).all()
    assert np.all(result.overlap[result.used] == 0)


@pytest.mark.parametrize("kind", ["flat", "short", "cancelled"])
def test_unusable_inputs_have_controlled_errors(kind):
    data = signal(seconds=3 if kind == "short" else 8)
    if kind == "flat":
        data[:] = 0
    with pytest.raises(ValueError, match="有效窗口|4 秒|取消"):
        analyze(data, 250, ["Fp1", "Cz"], OPTIONS, lambda: kind == "cancelled")


def test_short_calibration_reduces_cv_without_using_a_fixed_threshold(monkeypatch):
    import autoreject

    calls = []

    def threshold(epochs, **kwargs):
        calls.append((len(epochs), kwargs["cv"]))
        return {"eeg": 100e-6}

    monkeypatch.setattr(autoreject, "get_rejection_threshold", threshold)
    result = analyze(signal(seconds=4), 250, ["Fp1", "Cz"], OPTIONS)
    assert calls == [(4, 4)]
    assert result["quality"]["used_windows"] == 1


def test_band_statistics_keep_channel_ratio_semantics_and_missing_regions():
    frequencies = np.arange(0, 80.25, 0.25)
    power = np.zeros((3, len(frequencies)))
    power[:, frequencies == 6] = np.array([50, 200, 50])[:, None] / 0.25
    power[:, frequencies == 20] = np.array([50, 50, 200])[:, None] / 0.25
    summary, regions, _ = _statistics(frequencies, power, ["Fp1", "Fp2", "F7"])
    assert summary[5]["absolute"] == pytest.approx((1 + 4 + 0.25) / 3)
    assert regions[1]["powers"] == [None] * 5


def test_old_window_configuration_is_not_silently_used():
    with pytest.raises(ValueError, match="4 秒"):
        analyze(signal(), 250, ["Fp1", "Cz"], {**OPTIONS, "window_seconds": 2})
