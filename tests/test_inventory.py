"""The header-only, resumable folder inventory (#329).

Every fixture is generated here, a few hundred bytes each: no audio decode, no real pack.
"""

import os
import struct

import pytest

from foley import audio_headers
from foley.embedded_metadata import (
    fields_from_chunks,
    parse_cue_points,
    parse_list_info,
    read_cue_points,
    read_metadata_chunks,
)
from foley.index import inventory
from foley.index.inventory import (
    JsonlStore,
    MissingTagReaderError,
    partial_content_id,
    read_tags,
    scan_folder,
    update_inventory,
)


def _chunk(chunk_id: bytes, payload: bytes) -> bytes:
    return chunk_id + struct.pack("<I", len(payload)) + payload + b"\0" * (len(payload) & 1)


def _info(**fields) -> bytes:
    body = b"INFO" + b"".join(_chunk(k.encode(), v.encode() + b"\0") for k, v in fields.items())
    return _chunk(b"LIST", body)


def _cues(points) -> bytes:
    """``points``: (id, sample offset, label) -> a ``cue `` chunk and an ``adtl`` LIST."""
    cue = struct.pack("<I", len(points)) + b"".join(
        struct.pack("<I I 4s I I I", i, off, b"data", 0, 0, off) for i, off, _ in points
    )
    adtl = b"adtl" + b"".join(
        _chunk(b"labl", struct.pack("<I", i) + label.encode() + b"\0")
        for i, _, label in points
    )
    return _chunk(b"cue ", cue) + _chunk(b"LIST", adtl)


def make_wav(*extra: bytes, rate=48000, channels=2, bits=16, frames=480) -> bytes:
    align = channels * bits // 8
    fmt = _chunk(b"fmt ", struct.pack("<HHIIHH", 1, channels, rate, rate * align, align, bits))
    data = _chunk(b"data", b"\0" * (frames * align))
    body = b"WAVE" + fmt + data + b"".join(extra)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def make_aiff(*, rate=44100, channels=1, bits=16, frames=441) -> bytes:
    exponent = 16383 + rate.bit_length() - 1
    mantissa = rate << (63 - (rate.bit_length() - 1))
    comm = struct.pack(">HIH", channels, frames, bits) + struct.pack(">HQ", exponent, mantissa)
    ssnd = struct.pack(">II", 0, 0) + b"\0" * (frames * channels * bits // 8)
    body = b"AIFF" + b"COMM" + struct.pack(">I", 18) + comm + b"SSND" + struct.pack(">I", len(ssnd)) + ssnd
    return b"FORM" + struct.pack(">I", len(body)) + body


def make_flac(*, rate=96000, channels=2, bits=24, frames=1000) -> bytes:
    packed = (rate << 44) | ((channels - 1) << 41) | ((bits - 1) << 36) | frames
    info = b"\0\x10\0\x10" + b"\0\0\0\0\0\0" + struct.pack(">Q", packed) + b"\0" * 16
    return b"fLaC" + bytes([0x80]) + struct.pack(">I", len(info))[1:] + info


@pytest.fixture
def library(tmp_path):
    (tmp_path / "wav").mkdir()
    (tmp_path / "wav" / "rain.wav").write_bytes(
        make_wav(_info(INAM="Rain", ICMT="Rain on a tin roof", IKEY="rain; roof"),
                 _cues([(1, 100, "start"), (2, 300, "drip")]))
    )
    (tmp_path / "wav" / "plain.WAV").write_bytes(make_wav())
    (tmp_path / "hit.aiff").write_bytes(make_aiff())
    (tmp_path / "tone.flac").write_bytes(make_flac())
    (tmp_path / "notes.txt").write_text("not audio")
    (tmp_path / ".hidden.wav").write_bytes(make_wav())
    return tmp_path


def test_audio_headers_from_wav_aiff_flac():
    wav = audio_headers.read_audio_header(make_wav(rate=48000, frames=480))
    assert (wav["format"], wav["sample_rate"], wav["channels"], wav["frames"]) == ("wav", 48000, 2, 480)
    assert wav["duration_s"] == pytest.approx(0.01)
    aiff = audio_headers.read_audio_header(make_aiff(rate=44100, frames=441))
    assert (aiff["format"], aiff["sample_rate"], aiff["bits_per_sample"]) == ("aiff", 44100, 16)
    assert aiff["duration_s"] == pytest.approx(0.01)
    flac = audio_headers.read_audio_header(make_flac())
    assert (flac["format"], flac["sample_rate"], flac["channels"], flac["bits_per_sample"], flac["frames"]) == (
        "flac", 96000, 2, 24, 1000,
    )
    assert audio_headers.read_audio_header(b"not audio at all") == {}
    assert audio_headers.read_audio_header(make_wav()[:20]) == {}


def test_list_info_and_cue_labels_are_read():
    wav = make_wav(_info(INAM="Rain", ICMT="Heavy"), _cues([(7, 100, "start"), (9, 300, "drip")]))
    assert parse_list_info(b"INFO" + _chunk(b"INAM", b"Rain\0")) == {"INAM": "Rain"}
    assert parse_list_info(b"adtl") == {}
    assert read_metadata_chunks(wav)["info"] == {"INAM": "Rain", "ICMT": "Heavy"}
    assert fields_from_chunks(read_metadata_chunks(wav)) == {"caption": "Heavy", "fx_name": "Rain"}
    assert read_cue_points(wav) == [
        {"id": 7, "position": 100, "label": "start"},
        {"id": 9, "position": 300, "label": "drip"},
    ]
    assert parse_cue_points(b"") == []


def test_scan_lists_one_row_per_audio_file_from_headers(library):
    rows = {r.path: r for r in scan_folder(library, tags=False)}
    assert sorted(rows) == ["hit.aiff", "tone.flac", "wav/plain.WAV", "wav/rain.wav"]  # no txt, no hidden
    rain = rows["wav/rain.wav"]
    assert rain.header["sample_rate"] == 48000 and rain.size == (library / "wav/rain.wav").stat().st_size
    assert rain.fields == {"caption": "Rain on a tin roof", "fx_name": "Rain", "tags": ["rain", "roof"]}
    assert [c["label"] for c in rain.cues] == ["start", "drip"]
    assert rows["hit.aiff"].header["format"] == "aiff" and rows["tone.flac"].header["format"] == "flac"
    assert all(r.partial_id and r.error is None for r in rows.values())


def test_resume_keeps_matching_rows_untouched_and_rereads_changes(library, monkeypatch):
    first = {r.path: r for r in scan_folder(library, tags=False)}
    calls = []
    real = inventory.read_row
    monkeypatch.setattr(inventory, "read_row", lambda path, **kw: calls.append(path.name) or real(path, **kw))

    second = {r.path: r for r in scan_folder(library, previous=first, tags=False)}
    assert calls == []  # nothing re-read
    assert all(second[p] is first[p] for p in first)  # the very same rows

    target = library / "hit.aiff"
    target.write_bytes(make_aiff(frames=882))  # size and mtime change
    third = {r.path: r for r in scan_folder(library, previous=first, tags=False)}
    assert calls == ["hit.aiff"]
    assert third["hit.aiff"].header["frames"] == 882
    assert third["tone.flac"] is first["tone.flac"]


def test_update_inventory_reports_and_prunes(library, tmp_path):
    store = JsonlStore(tmp_path / "inv.jsonl")
    assert update_inventory(store, library, tags=False).added == 4
    store.save()
    store = JsonlStore(tmp_path / "inv.jsonl")  # a fresh process
    assert len(store) == 4
    (library / "tone.flac").write_bytes(make_flac(frames=2000))
    os.utime(library / "hit.aiff", ns=(1, 1))
    rep = update_inventory(store, library, tags=False)
    assert (rep.added, rep.changed, rep.kept, rep.removed) == (0, 2, 2, 0)
    (library / "wav" / "plain.WAV").unlink()
    rep = update_inventory(store, library, tags=False)
    assert (rep.removed, rep.kept) == (1, 3)
    assert "wav/plain.WAV" not in store


def test_partial_id_is_a_pre_key_not_a_content_hash(tmp_path):
    head = b"\0" * 64 * 1024
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(head + b"A" * 1000 + head)
    b.write_bytes(head + b"B" * 1000 + head)  # same size, silent head and tail, different middle
    size = a.stat().st_size
    assert partial_content_id(a, size) == partial_content_id(b, size)  # the documented collision
    c = tmp_path / "c"
    c.write_bytes(b"x" + a.read_bytes()[1:])
    assert partial_content_id(c, size) != partial_content_id(a, size)
    # the id function is a seam
    rows = list(scan_folder(tmp_path, extensions={".none"}, id_fn=lambda p, s: "x"))
    assert rows == []


def test_id_fn_seam_and_damaged_file(tmp_path):
    (tmp_path / "bad.wav").write_bytes(b"RIFF")
    (tmp_path / "ok.wav").write_bytes(make_wav())
    rows = {r.path: r for r in scan_folder(tmp_path, id_fn=lambda p, s: f"id-{s}", tags=False)}
    assert rows["ok.wav"].partial_id.startswith("id-")
    assert rows["bad.wav"].header == {} and rows["bad.wav"].error is None  # unreadable header is just empty


def test_missing_mutagen_is_an_informative_error(library, monkeypatch):
    monkeypatch.setattr(inventory, "_mutagen_installed", lambda: False)
    with pytest.raises(MissingTagReaderError, match=r"foley\[tags\]"):
        list(scan_folder(library, tags=True))
    assert len(list(scan_folder(library))) == 4  # tags=None: used only when installed
    monkeypatch.setitem(__import__("sys").modules, "mutagen", None)  # import fails
    with pytest.raises(MissingTagReaderError):
        read_tags(library / "tone.flac")


def test_tags_from_mutagen_when_installed(library):
    pytest.importorskip("mutagen")
    rows = {r.path: r for r in scan_folder(library, tags=True)}
    assert rows["tone.flac"].tags == {}  # a fixture with no tags reads as none
