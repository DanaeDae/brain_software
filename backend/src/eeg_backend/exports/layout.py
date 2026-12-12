"""Exact data-record layout and explicit physical-to-digital quantization."""

import math
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, localcontext
from fractions import Fraction

import numpy as np

from eeg_backend.domain.exports import ExportError, ExportFormat


@dataclass(frozen=True)
class RecordLayout:
    samples_per_record: int
    record_duration: float
    record_count: int


@dataclass(frozen=True)
class ChannelScale:
    physical_min: float
    physical_max: float
    digital_min: int
    digital_max: int

    @property
    def step(self) -> float:
        return (self.physical_max - self.physical_min) / (self.digital_max - self.digital_min)


def choose_layout(n: int, fs: int) -> RecordLayout:
    def fail():
        raise ExportError("unsupported_record_layout", "样本数或采样率无法精确表示为标准数据记录")

    if n <= 0 or fs <= 0:
        fail()
    per_record = math.gcd(n, fs)
    duration = Fraction(per_record, fs)
    with localcontext() as context:
        context.prec = 32
        text = format(Decimal(duration.numerator) / Decimal(duration.denominator), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if (
        len(text) > 8
        or Fraction(text) != duration
        or not Fraction(1, 1000) <= duration <= 60
        or (duration * 100_000).denominator != 1
    ):
        fail()
    return RecordLayout(per_record, float(duration), n // per_record)


def _header_bound(value: float, lower: bool) -> float:
    original = Decimal(str(value))
    if not original:
        return 0.0
    with localcontext() as context:
        context.prec = 340
        for precision in range(7, 0, -1):
            unit = Decimal(10) ** (original.adjusted() - precision + 1)
            rounded = original.quantize(unit, rounding=ROUND_FLOOR if lower else ROUND_CEILING)
            text = format(rounded, "f")
            if "." in text:
                text = text.rstrip("0").rstrip(".")
            if len(text) <= 8:
                return float(text)
    raise ExportError("integrity_failed", "幅值范围无法在标准文件头中精确表示")


def choose_scale(lo: float, hi: float, format: ExportFormat) -> ChannelScale:
    if format not in {"edf", "bdf"}:
        raise ExportError("invalid_format", "请选择 EDF 或 BDF 格式", 422)
    lo, hi = float(lo), float(hi)
    if not math.isfinite(lo) or not math.isfinite(hi) or lo > hi:
        raise ExportError("integrity_failed", "原始记录包含无效幅值")
    if lo == hi:
        margin = max(1.0, abs(lo) * 0.01)
        lo, hi = lo - margin, hi + margin
    physical_min, physical_max = _header_bound(lo, True), _header_bound(hi, False)
    if not physical_min < physical_max:
        raise ExportError("integrity_failed", "通道幅值范围无效")
    bits = 16 if format == "edf" else 24
    return ChannelScale(physical_min, physical_max, -(2 ** (bits - 1)), 2 ** (bits - 1) - 1)


def quantize(values: np.ndarray, scale: ChannelScale) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    if (
        not np.isfinite(values).all()
        or np.any(values < scale.physical_min)
        or np.any(values > scale.physical_max)
    ):
        raise ExportError("integrity_failed", "原始幅值无效或超出已验证范围")
    codes = np.rint((values - scale.physical_min) / scale.step + scale.digital_min)
    if np.any(codes < scale.digital_min) or np.any(codes > scale.digital_max):
        raise ExportError("integrity_failed", "数字量化超出格式范围")
    return np.ascontiguousarray(codes, dtype=np.int32)
