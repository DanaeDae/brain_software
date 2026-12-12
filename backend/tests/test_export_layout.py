import numpy as np
import pytest

from eeg_backend.domain.exports import ExportError
from eeg_backend.exports.layout import choose_layout, choose_scale, quantize


@pytest.mark.parametrize("n", [1, 249, 250, 251, 449935])
def test_layout_preserves_every_sample(n):
    r = choose_layout(n, 250)
    assert r.samples_per_record * r.record_count == n
    assert r.record_duration * 250 == r.samples_per_record
    assert 0.001 <= r.record_duration <= 60
    assert len(str(r.record_duration)) <= 8


def test_short_tail_layout():
    r = choose_layout(449935, 250)
    assert (r.samples_per_record, r.record_duration, r.record_count) == (5, 0.02, 89987)


@pytest.mark.parametrize("fmt,bounds", [("edf", (-32768, 32767)), ("bdf", (-8388608, 8388607))])
def test_physical_roundtrip_within_half_step(fmt, bounds):
    values = np.linspace(-123.45678, 456.78901, 1301)
    scale = choose_scale(values.min(), values.max(), fmt)
    assert (scale.digital_min, scale.digital_max) == bounds
    assert scale.physical_min <= values.min() <= values.max() <= scale.physical_max
    for value in (scale.physical_min, scale.physical_max):
        text = (
            format(value, "f").rstrip("0").rstrip(".") if "." in format(value, "f") else str(value)
        )
        assert len(text) <= 8
    digits = quantize(values, scale)
    assert digits.dtype == np.int32
    assert digits.min() >= bounds[0] and digits.max() <= bounds[1]
    restored = scale.physical_min + (digits.astype(float) - scale.digital_min) * scale.step
    assert np.max(np.abs(restored - values)) <= scale.step * 0.5 + 1e-10


@pytest.mark.parametrize("value", [0, 500, -500])
def test_constant_channel_has_nonzero_range(value):
    scale = choose_scale(value, value, "edf")
    assert scale.physical_min < value < scale.physical_max
    assert quantize(np.array([value]), scale).shape == (1,)


@pytest.mark.parametrize(
    "lo,hi",
    [
        (float("nan"), 1),
        (-1, float("inf")),
        (2, 1),
        (-1e20, 1e20),
        (np.finfo(float).max, np.finfo(float).max),
    ],
)
def test_nonfinite_and_unrepresentable_range_rejected(lo, hi):
    with pytest.raises(ExportError):
        choose_scale(lo, hi, "edf")


def test_quantization_rejects_clipping_and_nan():
    scale = choose_scale(-1, 1, "edf")
    for values in ([float("nan")], [2]):
        with pytest.raises(ExportError):
            quantize(np.array(values), scale)


@pytest.mark.parametrize("n,fs", [(0, 250), (10, 0), (1, 256), (1, 2000)])
def test_unsupported_record_duration_is_explicit(n, fs):
    with pytest.raises(ExportError, match="数据记录"):
        choose_layout(n, fs)
