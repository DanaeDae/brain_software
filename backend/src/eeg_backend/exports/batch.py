"""Sequential standard conversions packaged into a bounded, flat ZIP archive."""

import re
import shutil
from datetime import datetime
from functools import partial
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from eeg_backend.domain.exports import ExportCancelled, ExportError, ExportFile


def member_names(sources, format):
    used = set()
    result = []
    for source in sources:
        fallback = (
            f"AB32-TEST-{source.record_id}"
            if source.source_type == "ab32_test"
            else f"EEG-{source.record_id}"
        )
        # Keep human EEG numbers, including AB32-TEST; never permit paths or control characters.
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source.eeg_number or fallback).strip(". _")[:100]
        stem = stem or fallback
        if source.source_type == "ab32_test" and not stem.upper().startswith("AB32-TEST"):
            stem = f"AB32-TEST-{stem}"
        if stem.split(".", 1)[0].upper() in {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *[f"COM{i}" for i in range(1, 10)],
            *[f"LPT{i}" for i in range(1, 10)],
        }:
            stem = f"EEG-{stem}"
        name, suffix = f"{stem}.{format}", 2
        while name.casefold() in used:
            name = f"{stem}-{suffix}.{format}"
            suffix += 1
        used.add(name.casefold())
        result.append(name)
    return result


class _QuotaArchive:
    """Account for the archive plus the member still on disk before every ZIP write."""

    def __init__(self, raw, limits, cancelled):
        self.raw, self.limits, self.cancelled = raw, limits, cancelled

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def write(self, block):
        if self.cancelled():
            raise ExportCancelled()
        path = self.raw.name
        used = sum(
            item.stat().st_size
            for item in self.raw_path.parent.iterdir()
            if item.is_file() and str(item) != path
        )
        projected = max(self.raw_path.stat().st_size, self.raw.tell() + len(block))
        if used + projected > self.limits.max_bytes or shutil.disk_usage(
            self.raw_path.parent
        ).free < self.limits.reserve_bytes + len(block):
            raise ExportError("insufficient_space", "导出临时空间不足")
        return self.raw.write(block)

    @property
    def raw_path(self):
        return Path(self.raw.name)


def convert_batch(config, *, convert_record, report, cancelled):
    destination = config.destination
    temporary = destination.with_name(destination.name + ".partial")
    member = destination.parent / f"member.{config.format}"
    if destination.exists() or temporary.exists() or member.exists():
        raise ExportError("export_failed", "导出目标不可使用")
    names = member_names(config.sources, config.format)
    try:
        with temporary.open("x+b", buffering=0) as raw:
            with ZipFile(
                _QuotaArchive(raw, config.limits, cancelled), "w", compression=ZIP_STORED
            ) as archive:
                for index, (source, name) in enumerate(zip(config.sources, names, strict=True)):
                    if cancelled():
                        raise ExportCancelled()
                    # Keep enough room for the current member's copy in the archive and ZIP headers.
                    budget = (
                        config.limits.max_bytes - temporary.stat().st_size - 4096 * len(names)
                    ) // 2
                    limits = config.limits.model_copy(update={"max_bytes": max(0, budget)})
                    report("validating", 0, index=index, current=source.record_id, force=True)
                    result = convert_record(
                        source,
                        config.format,
                        member,
                        limits=limits,
                        report=partial(report, index=index, current=source.record_id),
                        cancelled=cancelled,
                    )
                    size, copied = result.size_bytes, 0
                    report("packing", 0, index=index, current=source.record_id, force=True)
                    with (
                        member.open("rb") as source_file,
                        archive.open(name, "w", force_zip64=True) as target,
                    ):
                        while block := source_file.read(
                            min(config.limits.block_bytes, 1024 * 1024)
                        ):
                            if cancelled():
                                raise ExportCancelled()
                            target.write(block)
                            copied += len(block)
                            report(
                                "packing",
                                copied / max(size, 1),
                                index=index,
                                current=source.record_id,
                            )
                    member.unlink()
                    report("packing", 1, index=index, current=source.record_id, force=True)
        if cancelled():
            raise ExportCancelled()
        temporary.replace(destination)
        return ExportFile(
            path=destination,
            filename=f"EEG-export-{datetime.now():%Y%m%d-%H%M%S}.zip",
            size_bytes=destination.stat().st_size,
            sample_count=0,
            sample_rate=0,
            channel_count=0,
        )
    finally:
        temporary.unlink(missing_ok=True)
        member.unlink(missing_ok=True)
        member.with_name(member.name + ".partial").unlink(missing_ok=True)
