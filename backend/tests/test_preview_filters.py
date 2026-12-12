import struct

import numpy as np
import pytest
from brainflow.data_filter import DataFilter, FilterTypes, NoiseTypes

from eeg_backend.acquisition.preview_filters import PreviewFilter
from eeg_backend.domain.acquisition import PreviewFilterSettings


def test_encoding_a_precomputed_preview_window_preserves_the_wire_frame():
    rate = 250
    raw = np.stack([np.sin(np.arange(rate)), np.cos(np.arange(rate))])
    preview = PreviewFilter(PreviewFilterSettings(notch="power50"), rate, 2)
    preview.append(raw)
    window = reference_preview(raw, rate, "power50", False)
    expected = struct.pack("<QII", 500, rate, 2) + window.astype("<f4").tobytes()

    assert preview.frame(750) == expected
    assert preview.frame(750, window=preview.window()) == expected


def reference_preview(raw, rate, notch, bandpass, bandpass_order=4):
    frame = np.zeros((len(raw), 22 * rate), dtype=np.float64)
    samples = raw[:, -22 * rate:].astype(np.float32)
    frame[:, -samples.shape[1]:] = samples
    for channel in frame:
        if notch == "narrow50":
            DataFilter.perform_bandstop(channel, rate, 48, 52, 4, FilterTypes.BUTTERWORTH, 1.0)
        if bandpass:
            DataFilter.perform_bandpass(
                channel, rate, 0.5, 70, bandpass_order, FilterTypes.BUTTERWORTH, 1.0,
            )
        if notch == "power50":
            DataFilter.remove_environmental_noise(channel, rate, NoiseTypes.FIFTY)
    return frame[:, -min(raw.shape[1], rate * 20):].astype(np.float32)


@pytest.mark.parametrize("order", [1, 2, 3, 4])
def test_preview_uses_selected_bandpass_order(order):
    rate = 500
    time = np.arange(2 * rate) / rate
    raw = (np.sin(2 * np.pi * 10 * time) + np.sin(2 * np.pi * 100 * time))[None, :]
    settings = PreviewFilterSettings(
        notch="power50", low_hz=0.5, high_hz=70, bandpass_order=order,
    )
    preview = PreviewFilter(settings, rate, 1)
    preview.append(raw)
    np.testing.assert_array_equal(
        preview.window(), reference_preview(raw, rate, "power50", True, order),
    )


@pytest.mark.parametrize(("field", "cutoff", "filter_signal", "order"), [
    ("low_hz", 5, DataFilter.perform_highpass, 2),
    ("high_hz", 15, DataFilter.perform_lowpass, None),
])
def test_preview_uses_only_the_configured_cutoff(field, cutoff, filter_signal, order):
    rate = 250
    t = np.arange(2 * rate) / rate
    raw = (np.sin(2 * np.pi * 2 * t) + np.sin(2 * np.pi * 40 * t))[None, :]
    snapshot = {"preview_filters": {"notch": "off", field: cutoff, "bandpass_order": order}}
    preview = PreviewFilter.from_snapshot(snapshot, rate, 1)
    assert preview is not None
    preview.append(raw)
    expected = np.zeros(22 * rate)
    expected[-len(t):] = raw[0].astype(np.float32)
    filter_signal(expected, rate, cutoff, order or 4, FilterTypes.BUTTERWORTH, 1.0)
    np.testing.assert_array_equal(preview.window()[0], expected[-len(t):].astype(np.float32))


@pytest.mark.parametrize("notch,bandpass", [
    ("off", True), ("power50", False), ("power50", True),
    ("narrow50", False), ("narrow50", True),
])
@pytest.mark.parametrize("rate", [250, 500, 1000])
def test_preview_matches_brainflow_over_moving_gui_window(rate, notch, bandpass):
    t = np.arange(24 * rate) / rate
    samples = np.stack([
        np.sign(np.sin(2 * np.pi * t)) + np.sin(2 * np.pi * 49 * t),
        0.3 + np.sin(2 * np.pi * 52 * t),
    ])
    settings = PreviewFilterSettings(
        notch=notch, low_hz=0.5 if bandpass else None, high_hz=70 if bandpass else None,
    )
    preview = PreviewFilter(settings, rate, 2)
    start = 0
    for end in (7, 12 * rate, 21 * rate, 22 * rate + 17, 24 * rate):
        original = samples[:, start:end].tolist()
        preview.append(original)
        expected = reference_preview(samples[:, :end], rate, notch, bandpass)
        np.testing.assert_array_equal(preview.window(), expected)
        assert original == samples[:, start:end].tolist()
        start = end


def test_forward_backward_notch_revises_samples_near_latest_edge():
    rate = 250
    t = np.arange(rate * 2) / rate
    source = np.sin(2 * np.pi * 50 * t)[None, :]
    preview = PreviewFilter(PreviewFilterSettings(notch="power50"), rate, 1)
    preview.append(source[:, :rate].tolist())
    first = preview.window()
    preview.append(source[:, rate:].tolist())
    second = preview.window()
    assert np.max(np.abs(first[0, -10:] - second[0, rate - 10:rate])) > 0.1


def test_spectrum_filter_history_starts_after_discontinuity():
    from eeg_backend.acquisition.preview_filters import PreviewFilter

    rate = 250
    snapshot = {"preview_filters": {"notch": "narrow50", "low_hz": 1, "high_hz": 70}}
    post_gap = np.sin(2 * np.pi * 10 * np.arange(300) / rate)[None, :]
    mixed = PreviewFilter.from_snapshot(snapshot, rate, 1)
    fresh = PreviewFilter.from_snapshot(snapshot, rate, 1)
    mixed.append(np.full((1, 5000), 1000))
    mixed.append(post_gap)
    fresh.append(post_gap)
    assert not np.allclose(mixed.window()[:, -300:], fresh.window())
    np.testing.assert_array_equal(mixed.window(history_samples=300), fresh.window())
