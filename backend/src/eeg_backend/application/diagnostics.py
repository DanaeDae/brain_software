"""Read only approved desktop diagnostic events from bounded local files."""

import heapq
import io
import json
import os
import stat
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Lock
from zipfile import ZIP_DEFLATED, ZipFile

from eeg_backend.runtime.diagnostic_build import sanitize_build
from eeg_backend.runtime.diagnostics import (
    EVENTS,
    IDENTIFIER,
    SEGMENT_BYTES,
    SOURCE_BYTES,
    VERSION,
    event_fields,
    log_files,
)

SOURCES = ("client", "backend")
MAX_LINE_BYTES = 4096
_COVERAGE_LIMIT = 128
_coverage_lock = Lock()
_coverage = OrderedDict()


@dataclass(frozen=True, slots=True)
class SegmentCoverage:
    first: datetime | None
    last: datetime | None
    incomplete: bool


def _file_key(stream):
    info = os.fstat(stream.fileno())
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def parse_timestamp(value):
    if not isinstance(value, str) or len(value) > 40 or "T" not in value:
        raise ValueError("invalid timestamp")
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("timezone required")
    return result


def parse_event(line, source):
    row = json.loads(line)
    code = row["event_code"]
    version, run_id = row["version"], row["run_id"]
    definition = EVENTS[code]
    if (
        definition[0] != source
        or row["source"] != source
        or type(row["schema_version"]) is not int
        or row["schema_version"] != 1
        or not isinstance(version, str)
        or len(version) > 64
        or not VERSION.fullmatch(version)
        or not isinstance(run_id, str)
        or not IDENTIFIER.fullmatch(run_id)
    ):
        raise ValueError("invalid event")
    time = parse_timestamp(row["occurred_at"])
    details = row.get("details", {})
    if not isinstance(details, dict):
        raise ValueError("invalid details")
    event = {
        "schema_version": 1,
        "occurred_at": time.isoformat(),
        "version": version,
        "level": definition[1],
        "source": source,
        "event_code": code,
        "run_id": run_id,
        "details": event_fields(details, code),
    }
    identity = row.get("acquisition_diagnostic_id")
    if isinstance(identity, str) and IDENTIFIER.fullmatch(identity):
        event["acquisition_diagnostic_id"] = identity
    if (build := sanitize_build(row.get("build"))) is not None:
        event["build"] = build
    return time, event


def open_regular(path):
    expected = path.lstat()
    if not stat.S_ISREG(expected.st_mode):
        raise OSError("not a regular file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    try:
        actual = os.fstat(descriptor)
        if not stat.S_ISREG(actual.st_mode) or not os.path.samestat(expected, actual):
            raise OSError("file changed while opening")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


class DiagnosticScan:
    def __init__(self, directory, start, end):
        self.directory = directory
        self.start, self.end = start, end
        self.cutoff = datetime.now().astimezone().date() - timedelta(days=13)
        self.earliest = self.latest = None
        self.missing = set()
        self.has_readable_source = False

    def _entries(self, source):
        for _ in range(2):
            try:
                return log_files(self.directory, source)
            except FileNotFoundError:
                if not self.directory.exists():
                    return []
            except OSError:
                break
        self.missing.add(source)
        return []

    def _lines(self, stream, size):
        remaining = size
        while remaining:
            line = stream.readline(min(MAX_LINE_BYTES + 1, remaining))
            if not line:
                yield None
                return
            remaining -= len(line)
            if not line.endswith(b"\n") or len(line) > MAX_LINE_BYTES:
                yield None
                while remaining and line and not line.endswith(b"\n"):
                    line = stream.readline(min(MAX_LINE_BYTES + 1, remaining))
                    remaining -= len(line)
                continue
            yield line

    def _include_coverage(self, first, last):
        if first is None:
            return
        self.has_readable_source = True
        if self.earliest is None or first < self.earliest:
            self.earliest = first
        if self.latest is None or last > self.latest:
            self.latest = last

    def _segment_rows(self, path, size, source, selected, level, use_coverage):
        first = last = None
        incomplete = False
        try:
            with open_regular(path) as stream:
                file_key = _file_key(stream)
                key = (path, file_key, self.cutoff, os.environ.get("TZ"))
                cacheable = use_coverage and file_key[2] == size
                cached = None
                if cacheable:
                    with _coverage_lock:
                        cached = _coverage.get(key)
                        if cached is not None:
                            _coverage.move_to_end(key)
                # Coverage remains exact even when the selected range misses an entire segment.
                if cached is not None and (
                    not selected or cached.first is None
                    or cached.last < self.start or cached.first >= self.end
                ):
                    self._include_coverage(cached.first, cached.last)
                    if cached.incomplete:
                        self.missing.add(source)
                    return
                for line in self._lines(stream, size):
                    if line is None:
                        incomplete = True
                        continue
                    try:
                        time, event = parse_event(line, source)
                    except (ValueError, KeyError, TypeError, RecursionError):
                        incomplete = True
                        continue
                    if time.astimezone().date() < self.cutoff:
                        continue
                    if first is None or time < first:
                        first = time
                    if last is None or time > last:
                        last = time
                    if selected and self.start <= time < self.end and (
                        level is None or event["level"] == level
                    ):
                        yield time, event
                if cacheable and _file_key(stream) == file_key:
                    with _coverage_lock:
                        _coverage[key] = SegmentCoverage(first, last, incomplete)
                        _coverage.move_to_end(key)
                        if len(_coverage) > _COVERAGE_LIMIT:
                            _coverage.popitem(last=False)
        except OSError:
            incomplete = True
        self._include_coverage(first, last)
        if incomplete:
            self.missing.add(source)

    def rows(self, source_filter=None, level=None, *, use_coverage=False):
        for source in SOURCES:
            budget = SOURCE_BYTES
            entries = self._entries(source)
            for path, day, _, size in reversed(entries):
                if day < self.cutoff.isoformat():
                    break
                if size > SEGMENT_BYTES or size > budget:
                    self.missing.add(source)
                    continue
                budget -= size
                yield from self._segment_rows(
                    path, size, source, source_filter in (None, source), level, use_coverage,
                )
            if entries and source not in self.missing:
                self.has_readable_source = True

    def summary(self):
        return {
            "missing_sources": sorted(self.missing),
            "coverage_from": self.earliest.isoformat() if self.earliest is not None else None,
            "coverage_to": self.latest.isoformat() if self.latest is not None else None,
        }

    def query(self, source, level, page, page_size):
        total = 0

        def ranked():
            nonlocal total
            for index, (time, event) in enumerate(self.rows(source, level, use_coverage=True)):
                total += 1
                yield time, -index, event

        offset = (page - 1) * page_size
        rows = heapq.nlargest(offset + page_size, ranked())[offset:]
        items = []
        for _, _, event in rows:
            summary = EVENTS[event["event_code"]][2]
            items.append(
                {
                    "occurred_at": event["occurred_at"],
                    "source": event["source"],
                    "level": event["level"],
                    "summary": summary,
                    "save_result": event["details"].get("save_result"),
                }
            )
        return {"items": items, "total": total, **self.summary()}

    def bundle(self, version, *, audit_csv=None, audit_incomplete=False):
        output = io.BytesIO()
        builds = {}
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            if audit_csv is not None:
                archive.writestr("eeg-audit.csv", audit_csv)
            with archive.open("events.jsonl", "w") as stream:
                for _, event in self.rows():
                    if (build := event.get("build")) is not None:
                        builds[build["id"]] = build
                    stream.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
            archive.writestr(
                "manifest.json",
                json.dumps(
                    {
                        "schema_version": 1,
                        "version": version,
                        "service_status": "available",
                        "requested_from": self.start.isoformat(),
                        "requested_to": self.end.isoformat(),
                        "builds": [builds[build_id] for build_id in sorted(builds)],
                        **({"audit_incomplete": audit_incomplete} if audit_csv is not None else {}),
                        **self.summary(),
                    },
                    ensure_ascii=False,
                ),
            )
        return output.getvalue()
