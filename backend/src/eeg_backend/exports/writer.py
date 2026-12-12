"""Write and independently check a standard derivative before publication."""

import math
import re
import shutil
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyedflib
from pyedflib._extensions._pyedflib import (
    set_physical_maximum,
    set_physical_minimum,
    set_starttime_subsecond,
)

from eeg_backend.domain.exports import (
    ExportCancelled,
    ExportError,
    ExportFile,
    ExportFormat,
    ExportLimits,
    ExportSource,
)
from eeg_backend.exports.annotations import SOURCE_MARKERS, encode_annotations
from eeg_backend.exports.layout import choose_layout, choose_scale, quantize
from eeg_backend.exports.reader import (
    check_cancelled,
    fingerprint,
    inspect_record,
    integrity,
    iter_signal_blocks,
)


def _ascii(value, max_length, fallback):
    value = str(value or "")
    if not value or len(value) > max_length or any(not 32 <= ord(ch) <= 126 for ch in value):
        return fallback
    return value.replace(" ", "_")


def _labels(descriptor):
    labels = [channel.name for channel in descriptor.channels]
    if len(set(labels)) != len(labels) or any(
        not label or len(label) > 16 or any(not 32 <= ord(ch) <= 126 for ch in label)
        for label in labels
    ):
        return [f"EEG{i + 1:06d}" for i in range(len(labels))]
    return labels


def _physical_bound_for_writer(value: float) -> float:
    # EDFlib truncates decimals when writing the 8-byte field. A decimal bound
    # rounded toward zero by float conversion can lose its last digit on write.
    # Move one float away from zero for serialization only, after header validation.
    if value.is_integer():
        return value
    return math.nextafter(value, math.copysign(math.inf, value))


def convert_record(
    source: ExportSource,
    format: ExportFormat,
    output: Path,
    *,
    limits: ExportLimits,
    report,
    cancelled,
) -> ExportFile:
    if format not in {"edf", "bdf"}:
        raise ExportError("invalid_format", "请选择 EDF 或 BDF 格式", 422)
    output = Path(output)
    temporary = output.with_name(output.name + ".partial")
    if (
        output.exists()
        or temporary.exists()
        or output.resolve().is_relative_to(source.recording_dir.resolve())
    ):
        raise ExportError("export_failed", "导出目标不可使用")
    try:
        scan = inspect_record(source, limits, report, cancelled)
        layout = choose_layout(scan.sample_count, scan.descriptor.sample_rate_hz)
        scales = [choose_scale(lo, hi, format) for lo, hi in scan.ranges]
        annotations = encode_annotations(source, scan, limits)
        # Reserve one annotation per channel/record; never rely on truncating packing.
        annotation_channels = max(1, math.ceil(len(annotations) / layout.record_count))
        if annotation_channels > 64:
            raise ExportError("annotation_capacity", "短记录无法容纳全部标记与元信息")
        channels = len(scales)
        estimated = (
            256 * (1 + channels + annotation_channels)
            + scan.sample_count * channels * (2 if format == "edf" else 3)
            + layout.record_count * annotation_channels * 256
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        if (
            estimated > limits.max_bytes
            or shutil.disk_usage(output.parent).free < estimated + limits.reserve_bytes
        ):
            raise ExportError("insufficient_space", "导出所需空间不足，请清理派生文件后重试")
        labels = _labels(scan.descriptor)
        start = datetime.fromtimestamp(scan.first_timestamp, timezone(timedelta(hours=8))).replace(
            tzinfo=None
        )
        start = start.replace(microsecond=start.microsecond // 100 * 100)
        if not 1985 <= start.year <= 2084:
            integrity("记录开始日期超出当前标准写入库支持范围")
        file_type = pyedflib.FILETYPE_EDFPLUS if format == "edf" else pyedflib.FILETYPE_BDFPLUS
        recording_marker = SOURCE_MARKERS[source.source_type]
        filename_prefix = "AB32-TEST" if source.source_type == "ab32_test" else "SIM"
        default_equipment = "AB32" if source.source_type == "ab32_test" else "BrainFlowSynthetic"
        examination_code = (
            source.eeg_number
            if source.eeg_number and re.fullmatch(r"EX-[0-9]{8}-[0-9]{4}", source.eeg_number)
            else None
        )
        admin_code = examination_code or f"EXAM{source.record_id}"
        equipment = _ascii(source.device.get("name"), 20, default_equipment)
        if examination_code:
            # EDFlib 1.17 shares a 42-byte budget between these recording fields.
            # Keep the full examination/source codes; full device data is in annotations.
            equipment = equipment[:42 - len(admin_code) - len(recording_marker) - 3]
        with pyedflib.EdfWriter(str(temporary), channels, file_type=file_type) as writer:
            writer.setSignalHeaders(
                [
                    {
                        "label": label,
                        "dimension": "uV",
                        "sample_frequency": scan.descriptor.sample_rate_hz,
                        "physical_min": scale.physical_min,
                        "physical_max": scale.physical_max,
                        "digital_min": scale.digital_min,
                        "digital_max": scale.digital_max,
                        "prefilter": "",
                        "transducer": "",
                    }
                    for label, scale in zip(labels, scales, strict=True)
                ]
            )
            with warnings.catch_warnings():
                # This warning is expected for exact-tail records; read-back checks fs/N.
                warnings.filterwarnings("ignore", message="Forcing a specific record_duration.*")
                writer.setDatarecordDuration(layout.record_duration)
            writer.set_number_of_annotation_signals(annotation_channels)
            writer.setPatientCode(_ascii(source.patient_id, 32, "UNKNOWN"))
            writer.setPatientName(_ascii(source.patient.get("name"), 32, "X"))
            writer.setSex(source.patient.get("sex", "unknown"))
            birthday = source.patient.get("birth_date")
            if birthday:
                writer.setBirthdate(date.fromisoformat(str(birthday)))
            writer.setEquipment(equipment)
            writer.setAdmincode(admin_code)
            writer.setRecordingAdditional(recording_marker)
            writer.setStartdatetime(start)
            # pyEDFlib 0.1.42 multiplies microseconds by 100; EDFlib uses 100 ns.
            if set_starttime_subsecond(writer.handle, start.microsecond * 10) != 0:
                integrity("无法设置标准文件亚秒起点")
            for i, scale in enumerate(scales):
                if (
                    set_physical_minimum(
                        writer.handle, i, _physical_bound_for_writer(scale.physical_min)
                    ) != 0
                    or set_physical_maximum(
                        writer.handle, i, _physical_bound_for_writer(scale.physical_max)
                    ) != 0
                ):
                    integrity("无法设置标准文件量化范围")
            count, records = 0, 0
            pending = np.empty((0, channels), dtype=np.int32)
            report("writing", 0)
            for block in iter_signal_blocks(scan, limits.block_bytes):
                check_cancelled(cancelled)
                codes = np.column_stack(
                    [quantize(block[:, i], scale) for i, scale in enumerate(scales)]
                )
                pending = np.concatenate((pending, codes))
                stop = len(pending) // layout.samples_per_record * layout.samples_per_record
                for offset in range(0, stop, layout.samples_per_record):
                    if records % 128 == 0:
                        check_cancelled(cancelled)
                    values = np.ascontiguousarray(
                        pending[offset : offset + layout.samples_per_record].T
                    ).ravel()
                    if writer.blockWriteDigitalSamples(values) != 0:
                        raise ExportError("export_failed", "标准文件样本写入失败")
                    records += 1
                pending = pending[stop:].copy()
                count += len(block)
                report("writing", count / scan.sample_count)
                if temporary.stat().st_size > limits.max_bytes:
                    raise ExportError("insufficient_space", "导出结果超过临时空间限额")
            if len(pending) or records != layout.record_count:
                integrity("数据记录布局与原始样本数不一致")
            for annotation in annotations:
                check_cancelled(cancelled)
                if (
                    writer.writeAnnotation(annotation.onset, annotation.duration, annotation.text)
                    != 0
                ):
                    raise ExportError("annotation_capacity", "标准文件标记写入失败")
        check_cancelled(cancelled)
        _verify(temporary, scan, scales, annotations, labels, start, limits, report, cancelled)
        if fingerprint(source.recording_dir) != scan.fingerprints:
            integrity("原始记录在转换期间发生变化")
        check_cancelled(cancelled)
        if temporary.stat().st_size > limits.max_bytes:
            raise ExportError("insufficient_space", "导出结果超过临时空间限额")
        temporary.replace(output)
        return ExportFile(
            path=output,
            filename=(
                f"{examination_code}.{format}"
                if examination_code
                else f"{filename_prefix}-{source.session_id}.{format}"
            ),
            size_bytes=output.stat().st_size,
            sample_count=scan.sample_count,
            sample_rate=scan.descriptor.sample_rate_hz,
            channel_count=channels,
        )
    except (ExportError, ExportCancelled):
        raise
    except Exception as error:
        raise ExportError("export_failed", "标准文件导出失败，请重试") from error
    finally:
        temporary.unlink(missing_ok=True)


def _verify(path, scan, scales, annotations, labels, start, limits, report, cancelled):
    report("verifying", 0)
    with pyedflib.EdfReader(str(path)) as reader:
        channels = len(scales)
        if (
            reader.signals_in_file != channels
            or reader.getNSamples().tolist() != [scan.sample_count] * channels
            or reader.getSampleFrequencies().tolist() != [scan.descriptor.sample_rate_hz] * channels
            or reader.getSignalLabels() != labels
            or reader.getRecordingAdditional() != SOURCE_MARKERS[scan.source.source_type]
            or reader.getAdmincode() != (
                scan.source.eeg_number
                if scan.source.eeg_number
                and re.fullmatch(r"EX-[0-9]{8}-[0-9]{4}", scan.source.eeg_number)
                else f"EXAM{scan.source.record_id}"
            )
            or [reader.getPhysicalDimension(i) for i in range(channels)] != ["uV"] * channels
            or abs((read_start(reader) - start).total_seconds()) > 1e-6
        ):
            integrity("标准文件头或样本数读回不一致")
        for i, scale in enumerate(scales):
            if (
                not math.isclose(
                    reader.getPhysicalMinimum(i), scale.physical_min, rel_tol=1e-14, abs_tol=1e-12
                )
                or not math.isclose(
                    reader.getPhysicalMaximum(i), scale.physical_max, rel_tol=1e-14, abs_tol=1e-12
                )
                or reader.getDigitalMinimum(i) != scale.digital_min
                or reader.getDigitalMaximum(i) != scale.digital_max
            ):
                integrity("标准文件量化范围读回不一致")
        offset = 0
        for block in iter_signal_blocks(scan, limits.block_bytes):
            check_cancelled(cancelled)
            for i, scale in enumerate(scales):
                actual = reader.readSignal(i, start=offset, n=len(block), digital=True)
                expected = quantize(block[:, i], scale)
                if not np.array_equal(actual, expected):
                    integrity("标准文件样本读回不一致")
            offset += len(block)
            report("verifying", offset / scan.sample_count)
        onsets, durations, texts = reader.readAnnotations()
        expected = sorted((a.onset, a.duration, a.text) for a in annotations)
        actual = sorted(zip(onsets.tolist(), durations.tolist(), texts.tolist(), strict=True))
        if len(actual) != len(expected):
            raise ExportError("annotation_capacity", "标准文件标记读回数量不一致")
        for got, wanted in zip(actual, expected, strict=True):
            if (
                got[2] != wanted[2]
                or abs(got[0] - wanted[0]) > 1e-6
                or abs(got[1] - wanted[1]) > 1e-6
            ):
                raise ExportError("annotation_capacity", "标准文件标记读回不一致")


def read_start(reader):
    """Correct the pinned reader wrapper's 100 ns to microsecond conversion."""
    return reader.getStartdatetime().replace(microsecond=0) + timedelta(
        microseconds=int(reader.starttime_subsecond) / 10
    )
