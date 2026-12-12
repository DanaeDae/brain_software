import json

import pyedflib
import pytest
from export_support import START, make_record

from eeg_backend.domain.acquisition import Marker
from eeg_backend.domain.exports import ExportError, ExportLimits
from eeg_backend.exports.annotations import encode_annotations
from eeg_backend.exports.reader import inspect_record


def encoded(source, limits=None):
    limits = limits or ExportLimits()
    scan = inspect_record(source, limits, lambda *_: None, lambda: False)
    return encode_annotations(source, scan, limits)


def decode(items, kind):
    groups = {}
    for text in items:
        if text.startswith(kind) and len(text) >= 22 and text[7] == ":":
            key = text[1:7]
            groups.setdefault(key, []).append((int(text[8:14]), text[22:]))
    return [json.loads("".join(value for _, value in sorted(parts))) for parts in groups.values()]


def test_utf8_annotations_roundtrip_and_marker_location(tmp_path):
    from test_export_writer import convert

    source = make_record(
        tmp_path / "source",
        251,
        markers=[Marker(value=9, sample_index=250, requested_at=START + 0.99)],
    )
    result = convert(source, tmp_path)
    with pyedflib.EdfReader(str(result.path)) as reader:
        onsets, _, texts = reader.readAnnotations()
        assert "SYNTHETIC" in texts
        assert onsets[list(texts).index("MARKER=9.0")] == pytest.approx(1)
        metadata = decode(texts, "M")[0]
        assert metadata["patient"]["name"] == "张三"
        assert metadata["device"]["name"] == "模拟设备"
        assert decode(texts, "E")[0]["requested_at"] == START + 0.99


def test_unlocated_request_is_metadata(tmp_path):
    source = make_record(
        tmp_path / "source", 251, markers=[Marker(value=1, requested_at=START + 0.01)]
    )
    annotations = encoded(source)
    assert not any(a.text.startswith("MARKER=") for a in annotations)
    requests = decode([a.text for a in annotations], "R")
    assert requests[0]["status"] == "UNLOCATED"
    assert requests[0]["requested_at"] == START + 0.01


def test_annotations_exactly_40_bytes_and_utf8_complete(tmp_path):
    source = make_record(tmp_path / "source", 251, patient={"name": "ASCII" * 30 + "中文" * 20})
    annotations = encoded(source)
    assert all(len(a.text.encode("utf-8")) <= 40 for a in annotations)
    assert any(len(a.text.encode("utf-8")) == 40 for a in annotations)
    assert (
        decode([a.text for a in annotations], "M")[0]["patient"]["name"] == source.patient["name"]
    )


@pytest.mark.parametrize(
    "limits",
    [
        ExportLimits(max_json_bytes=1),
        ExportLimits(max_annotations=1),
        ExportLimits(max_annotation_bytes=10),
    ],
)
def test_manifest_and_annotation_limits(tmp_path, limits):
    source = make_record(tmp_path / "source", 251)
    with pytest.raises(ExportError) as error:
        encoded(source, limits)
    assert error.value.code == "annotation_capacity"


def test_dense_annotations_in_short_record(tmp_path):
    from test_export_writer import convert

    source = make_record(tmp_path / "source", 1, patient={"name": "中文" * 10000})
    with pytest.raises(ExportError) as error:
        convert(source, tmp_path)
    assert error.value.code == "annotation_capacity"
