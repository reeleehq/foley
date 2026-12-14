"""The header-only, resumable folder inventory (#329).

Every fixture is generated here, a few hundred bytes each: no audio decode, no real pack.
"""

import os
import struct

import pytest

from foley import audio_headers
from foley.embedded_metadata import (
    READ_FIELDS,
    FIELDS,
    fields_from_chunks,
    read_embedded_metadata,
    write_embedded_metadata,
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
    raw = read_metadata_chunks(wav)
    assert fields_from_chunks(raw, fields=READ_FIELDS) == {"caption": "Heavy", "fx_name": "Rain"}
    assert fields_from_chunks(raw) == {}  # FIELDS, the writers' table, is unchanged
    assert read_metadata_chunks(wav, list_parsers={}) == {}  # INFO honours the parser seam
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


def test_a_clear_still_clears_a_caption_that_info_also_carries():
    """INFO is a read fallback of the inventory only: a writer's ``clear=`` is as before."""
    wav = make_wav(_info(ICMT="old comment"))
    out = write_embedded_metadata(wav, {"caption": "new"})
    cleared = write_embedded_metadata(out, {}, clear=["caption"])
    assert "caption" not in read_embedded_metadata(cleared)
    assert all(f.name != "caption" or all(loc.chunk != "info" for loc in f.read_from) for f in FIELDS)


def test_two_adtl_lists_are_parsed_separately():
    odd = b"adtl" + _chunk(b"labl", struct.pack("<I", 1) + b"a\0")  # an odd-sized sub-chunk, padded
    odd2 = b"adtl" + _chunk(b"note", struct.pack("<I", 2) + b"second\0")
    cue = _chunk(b"cue ", struct.pack("<I", 2) + b"".join(
        struct.pack("<I I 4s I I I", i, i * 10, b"data", 0, 0, i * 10) for i in (1, 2)))
    wav = make_wav(cue, _chunk(b"LIST", odd), _chunk(b"LIST", odd2))
    assert read_cue_points(wav) == [
        {"id": 1, "position": 10, "label": "a"},
        {"id": 2, "position": 20, "note": "second"},
    ]


def test_unknown_lengths_and_damaged_headers_are_none_or_empty():
    truncated = make_wav(frames=480)[:-100]
    head = audio_headers.read_audio_header(truncated)
    assert head["frames"] is None and head["duration_s"] is None
    assert audio_headers.read_audio_header(make_aiff()[:20]) == {}  # cut inside COMM
    stream = audio_headers.read_audio_header(make_flac(frames=0))
    assert stream["frames"] is None and stream["duration_s"] is None
    tagged = b"ID3\x04\0\0\0\0\0\x05" + b"\0" * 5 + make_flac(frames=1000)
    assert audio_headers.read_audio_header(tagged)["frames"] == 1000  # an ID3v2 prefix
    assert audio_headers.read_audio_header(b"ID3\x04\0\0\0\0\0\0notflac") == {}


def test_a_dangling_symlink_is_an_error_row_not_a_crash(tmp_path):
    (tmp_path / "ok.wav").write_bytes(make_wav())
    (tmp_path / "gone.wav").symlink_to(tmp_path / "missing.wav")
    rows = {r.path: r for r in scan_folder(tmp_path, tags=False)}
    assert rows["ok.wav"].error is None
    assert rows["gone.wav"].error and "FileNotFoundError" in rows["gone.wav"].error


def test_resume_rereads_error_rows_and_rows_read_differently(tmp_path, monkeypatch):
    (tmp_path / "a.flac").write_bytes(make_flac())
    first = {r.path: r for r in scan_folder(tmp_path, tags=False)}
    calls = []
    real = inventory.read_row
    monkeypatch.setattr(inventory, "read_row", lambda p, **kw: calls.append(p.name) or real(p, **kw))
    # same key, but asked to read with another id function: re-read
    list(scan_folder(tmp_path, previous=first, tags=False, id_fn=lambda p, s: "other"))
    assert calls == ["a.flac"]
    # an earlier error is retried
    calls.clear()
    first["a.flac"].error = "OSError: transient"
    assert list(scan_folder(tmp_path, previous=first, tags=False))[0].error is None
    assert calls == ["a.flac"]
    # rows read without tags are re-read once tags are asked for
    without_tags = {r.path: r for r in scan_folder(tmp_path, tags=False)}
    calls.clear()
    monkeypatch.setattr(inventory, "_mutagen_installed", lambda: True)
    monkeypatch.setattr(inventory, "read_tags", lambda p: {})
    list(scan_folder(tmp_path, previous=without_tags, tags=True))
    assert calls == ["a.flac"]


def test_prune_leaves_unreadable_folders_and_empty_roots_alone(tmp_path):
    root = tmp_path / "lib"
    (root / "locked").mkdir(parents=True)
    (root / "locked" / "x.wav").write_bytes(make_wav())
    (root / "y.wav").write_bytes(make_wav())
    store: dict = {}
    assert update_inventory(store, root, tags=False).added == 2
    # the whole root is empty now (an unmounted volume looks the same): nothing is pruned
    for f in (root / "y.wav", root / "locked" / "x.wav"):
        f.unlink()
    rep = update_inventory(store, root, tags=False)
    assert rep.pruned is False and rep.removed == 0 and len(store) == 2
    # a still-non-empty root prunes what is really gone
    (root / "z.wav").write_bytes(make_wav())
    rep = update_inventory(store, root, tags=False)
    assert rep.pruned and rep.removed == 2 and set(store) == {"z.wav"}
    # a folder the walk cannot read keeps its rows
    store["locked/x.wav"] = {"path": "locked/x.wav", "size": 1, "mtime_ns": 1}
    (root / "locked").chmod(0)
    try:
        if os.access(root / "locked", os.R_OK):  # running as root: permissions do not bite
            pytest.skip("directory permissions are not enforced for this user")
        rep = update_inventory(store, root, tags=False)
        assert "locked" in rep.unreadable and "locked/x.wav" in store
    finally:
        (root / "locked").chmod(0o755)


def test_extensions_may_be_given_without_the_dot(library):
    assert [r.path for r in scan_folder(library, extensions=["FLAC"], tags=False)] == ["tone.flac"]


def test_aiff_id3_tags_become_caption_and_tags(library):
    mutagen = pytest.importorskip("mutagen")
    from mutagen.aiff import AIFF
    from mutagen.id3 import APIC, COMM, TCON, TIT2

    path = library / "hit.aiff"
    audio = AIFF(path)
    audio.add_tags()
    audio.tags.add(TIT2(encoding=3, text="Door slam"))
    audio.tags.add(COMM(encoding=3, lang="eng", desc="", text="A heavy wooden door"))
    audio.tags.add(TCON(encoding=3, text="foley"))
    audio.tags.add(APIC(encoding=3, mime="image/png", type=3, desc="", data=b"\x89PNG"))
    audio.save()
    row = {r.path: r for r in scan_folder(library, tags=True)}["hit.aiff"]
    assert row.error is None
    assert row.tags["title"] == ["Door slam"] and row.tags["comment"] == ["A heavy wooden door"]
    assert "APIC" not in row.tags and not any("PNG" in v for vs in row.tags.values() for v in vs)
    assert row.fields == {"caption": "A heavy wooden door", "tags": ["foley"]}


# --- #337: one open per file, the full-hash pass, promotion ----------------------------------

import builtins
from pathlib import Path

from foley.index.inventory import (
    PromotedRecord,
    PromotionError,
    full_content_hash,
    hash_shared,
    promote,
)
from foley.index.license_sidecar import SidecarError

PACK_SIDECAR = 'license = "owned-pack"\nlicensor = "Sonniss"\npack = "GDC"\n'


def _opens(monkeypatch, root):
    """Count the opens of files under ``root`` made through ``open``."""
    seen = []
    real = builtins.open

    def counting(file, *a, **kw):
        if isinstance(file, (str, os.PathLike)) and str(file).startswith(str(root)):
            seen.append(Path(file).name)
        return real(file, *a, **kw)

    monkeypatch.setattr(builtins, "open", counting)
    return seen


@pytest.mark.parametrize("name", ["rain.wav", "hit.aiff", "tone.flac"])
def test_a_file_is_opened_once_for_id_header_chunks_and_cues(library, monkeypatch, name):
    path = next(library.rglob(name))
    seen = _opens(monkeypatch, library)
    row = inventory.read_row(path, root=library, tags=False)
    assert seen == [name] and row.error is None and row.header["format"]


def test_the_one_pass_gives_what_the_separate_reads_gave(library):
    path = library / "wav" / "rain.wav"
    row = inventory.read_row(path, root=library, tags=False)
    assert row.header == audio_headers.read_audio_header(path)
    assert row.fields == fields_from_chunks(read_metadata_chunks(path), fields=READ_FIELDS)
    assert row.cues == read_cue_points(path) and len(row.cues) == 2


def test_the_readers_take_an_open_file_and_leave_it_open(library):
    with open(library / "wav" / "rain.wav", "rb") as f:
        assert audio_headers.read_audio_header(f)["format"] == "wav"
        assert read_cue_points(f)
        assert read_metadata_chunks(f)
        assert not f.closed


def _clones(root, n=2, *, differ=False):
    """``n`` files of equal length with silent head and tail (one partial_id), 200 KB each."""
    (root / "c").mkdir(exist_ok=True)
    size = 200 * 1024
    for i in range(n):
        body = bytearray(size)
        if differ:
            body[size // 2] = i + 1  # the middle differs: head and tail do not show it
        (root / "c" / f"s{i}.wav").write_bytes(
            make_wav(frames=1) + bytes(body)  # trailing bytes after the chunks: ignored
        )
    return root


def test_hash_shared_reads_only_files_that_share_a_partial_id(tmp_path, monkeypatch):
    _clones(tmp_path, 2)
    (tmp_path / "solo.wav").write_bytes(make_wav(frames=7))
    store = {}
    update_inventory(store, tmp_path, tags=False)
    ids = {r["partial_id"] for r in store.values()}
    assert len(ids) == 2  # the two clones share one
    seen = _opens(monkeypatch, tmp_path)
    report = hash_shared(store, tmp_path)
    assert sorted(seen) == ["s0.wav", "s1.wav"]  # solo.wav is not read
    assert (report.groups, report.hashed, report.cached, report.collisions) == (1, 2, 0, 0)
    assert report.duplicates == [["c/s0.wav", "c/s1.wav"]]
    assert store["solo.wav"]["content_sha256"] is None
    assert store["c/s0.wav"]["content_sha256"] == full_content_hash(tmp_path / "c" / "s0.wav")


def test_hash_shared_tells_a_partial_id_collision_from_a_duplicate(tmp_path):
    _clones(tmp_path, 2, differ=True)
    store = {}
    update_inventory(store, tmp_path, tags=False)
    report = hash_shared(store, tmp_path)
    assert report.collisions == 1 and report.duplicates == []
    assert store["c/s0.wav"]["content_sha256"] != store["c/s1.wav"]["content_sha256"]


def test_the_hash_is_cached_across_rescans_and_dropped_when_the_file_changes(tmp_path, monkeypatch):
    _clones(tmp_path, 2)
    store = {}
    update_inventory(store, tmp_path, tags=False)
    hash_shared(store, tmp_path)
    update_inventory(store, tmp_path, tags=False)  # an unchanged rescan keeps the hash
    seen = _opens(monkeypatch, tmp_path)
    report = hash_shared(store, tmp_path)
    assert seen == [] and (report.hashed, report.cached) == (0, 2)
    changed = tmp_path / "c" / "s1.wav"  # one more byte: a new size
    changed.write_bytes(changed.read_bytes() + b"\0")
    os.utime(changed, ns=(1, 1))
    stale = hash_shared(store, tmp_path)  # changed since the scan: not hashed on a stale row
    assert stale.stale == 1
    update_inventory(store, tmp_path, tags=False)
    assert store["c/s1.wav"]["content_sha256"] is None  # the re-read row lost its hash


def _pack(tmp_path, *, sidecar=True, license_in_file=None):
    pack = tmp_path / "pack"
    pack.mkdir()
    wav = make_wav(_info(ICMT="A door"), _cues([(1, 10, "slam")]))
    if license_in_file:
        wav = write_embedded_metadata(
            wav, {"caption": "A door", "tags": ["door", "slam"], "ucs_catid": "DOORWood",
                  "license": license_in_file}
        )
    (pack / "door.wav").write_bytes(wav)
    if sidecar:
        (pack / "foley-license.toml").write_text(PACK_SIDECAR)
    return pack


def test_promote_builds_a_record_with_the_sidecar_licence_and_the_cues(tmp_path):
    pack = _pack(tmp_path, license_in_file="CC0-1.0")
    (row,) = scan_folder(pack, tags=False)
    record = promote(row, pack)
    assert isinstance(record, PromotedRecord)
    assert record.id == "file-" + full_content_hash(pack / "door.wav")
    assert (record.caption, record.tags, record.ucs_category) == ("A door", ["door", "slam"], "DOORWood")
    assert (record.format, record.sample_rate, record.channels) == ("wav", 48000, 2)
    assert Path(record.uri) == pack / "door.wav"  # os-native separators on Windows
    assert [c["label"] for c in record.cues] == ["slam"]
    assert record.license.license_id == "owned-pack" and record.license.rights_verified


def test_a_file_that_claims_a_wider_licence_does_not_widen_the_grant(tmp_path):
    pack = _pack(tmp_path, license_in_file="CC0-1.0")  # the file says CC0, the sidecar owned-pack
    (row,) = scan_folder(pack, tags=False)
    record = promote(row.to_dict(), pack)  # a row dict works too
    assert record.license.license_id == "owned-pack" and not record.license.ai_training_ok


def test_no_sidecar_means_no_promotion(tmp_path):
    pack = _pack(tmp_path, sidecar=False)
    (row,) = scan_folder(pack, tags=False)
    with pytest.raises(SidecarError):
        promote(row, pack)


def test_promotion_refuses_an_error_row_and_a_file_changed_since_the_scan(tmp_path):
    pack = _pack(tmp_path)
    (row,) = scan_folder(pack, tags=False)
    with pytest.raises(PromotionError, match="could not read"):
        promote(inventory.InventoryRow("door.wav", 0, 0, error="boom"), pack)
    f = pack / "door.wav"
    f.write_bytes(f.read_bytes() + b"\0")
    with pytest.raises(PromotionError, match="changed since"):
        promote(row, pack)


def test_a_partial_id_fn_resumes_and_two_lambdas_do_not_share_rows(library):
    """The id function's name is the same in every process for a partial, and never
    shared by two different lambdas (a stale pre-key would be reused)."""
    import functools

    pid = functools.partial(partial_content_id)
    assert inventory._signature(pid, False, "a.wav") == inventory._signature(
        functools.partial(partial_content_id), False, "a.wav"
    )
    first = {r.path: r for r in scan_folder(library, id_fn=lambda p, n: "X", tags=False)}
    second = {
        r.path: r
        for r in scan_folder(library, previous=first, id_fn=lambda p, n: "Y", tags=False)
    }
    assert {r.partial_id for r in second.values()} == {"Y"}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs here")
def test_a_fifo_is_an_error_row_not_a_hang(tmp_path):
    (tmp_path / "ok.wav").write_bytes(make_wav())
    os.mkfifo(tmp_path / "pipe.wav")
    rows = {r.path: r for r in scan_folder(tmp_path, tags=False)}
    assert rows["pipe.wav"].error == "not a regular file"
    assert rows["ok.wav"].error is None


def test_a_lambda_store_is_reread_in_another_process(tmp_path):
    """A counter restarts in every process: the first lambda of two runs must not share a name."""
    import subprocess
    import sys

    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "a.wav").write_bytes(make_wav())
    code = (
        "import sys; from foley.index.inventory import JsonlStore, update_inventory\n"
        "s = JsonlStore(sys.argv[1]); v = sys.argv[3]\n"
        "update_inventory(s, sys.argv[2], id_fn=lambda p, n: v, tags=False); s.save()\n"
        "print(s['a.wav']['partial_id'])"
    )
    store, lib = str(tmp_path / "inv.jsonl"), str(tmp_path / "lib")
    runs = [
        subprocess.run([sys.executable, "-c", code, store, lib, v], capture_output=True,
                       text=True, check=True).stdout.strip()
        for v in ("X", "Y")
    ]  # fmt: skip
    assert runs == ["X", "Y"]


def test_two_instances_methods_do_not_share_a_name():
    class C:
        def __init__(self, k):
            self.k = k

        def f(self, p, n):
            return str(self.k)

    assert inventory._id_fn_name(C(1).f) != inventory._id_fn_name(C(2).f)


# ── foley#343: progress, root, links, __main__ functions, bad rows ─────────────


def test_a_scan_saves_progress_as_it_goes(library, tmp_path):
    saves = []
    store = JsonlStore(tmp_path / "inv.jsonl")
    real = store.save
    store.save = lambda: (saves.append(len(store)), real())[1]
    update_inventory(store, library, tags=False, checkpoint_seconds=0)
    assert saves == [1, 2, 3, 4]  # a save as each row is written (a zero wait)
    saves.clear()
    update_inventory(store, library, tags=False, checkpoint_seconds=None)
    assert saves == []
    assert len(JsonlStore(tmp_path / "inv.jsonl")) == 4
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".tmp"] == []


def test_the_store_records_its_root_and_refuses_another_folder(library, tmp_path):
    store = JsonlStore(tmp_path / "inv.jsonl")
    update_inventory(store, library, tags=False)
    store.save()
    store = JsonlStore(tmp_path / "inv.jsonl")
    assert store.inventory_root == os.path.realpath(library)
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.wav").write_bytes(make_wav(b""))
    before = dict(store)
    with pytest.raises(inventory.InventoryRootError):
        update_inventory(store, other, tags=False)
    assert dict(store) == before  # nothing read into it, nothing pruned
    assert update_inventory(store, library, tags=False).pruned  # the right root as before


def test_the_root_is_recorded_before_the_first_row_so_an_interrupted_scan_keeps_it(tmp_path):
    folder = tmp_path / "lib"
    folder.mkdir()
    (folder / "a.wav").write_bytes(make_wav(b""))
    store = JsonlStore(tmp_path / "inv.jsonl")

    def boom(*a, **k):
        raise KeyboardInterrupt

    store.save = boom  # the first checkpoint interrupts the scan
    with pytest.raises(KeyboardInterrupt):
        update_inventory(store, folder, tags=False, checkpoint_seconds=0)
    assert store.inventory_root == os.path.realpath(folder)


def test_a_store_row_without_a_string_path_is_refused(tmp_path):
    store = JsonlStore(tmp_path / "inv.jsonl")
    with pytest.raises(ValueError, match="not an inventory row"):
        store["x"] = {"path": 3}
    (tmp_path / "bad.jsonl").write_text('{"path": 3}\n')
    with pytest.raises(ValueError, match="not an inventory row"):
        JsonlStore(tmp_path / "bad.jsonl")


def test_a_main_function_has_no_lasting_name():
    ns = {"__name__": "__main__"}
    exec("def f(p, n):\n    return 'x'", ns)
    assert inventory._id_fn_name(ns["f"]).startswith("f#")


def test_promote_refuses_a_link_to_a_file_outside_the_root(tmp_path):
    pack = _pack(tmp_path)
    outside = tmp_path / "outside.wav"
    outside.write_bytes(make_wav(_info(ICMT="elsewhere"), _cues([])))
    (pack / "linked.wav").symlink_to(outside)
    rows = {r.path: r for r in scan_folder(pack, tags=False)}
    with pytest.raises(inventory.PromotionError, match="outside"):
        inventory.promote(rows["linked.wav"], pack)
    assert inventory.promote(rows["door.wav"], pack).id.startswith("file-")


def test_a_refused_scan_leaves_the_store_without_a_root(tmp_path):
    store = JsonlStore(tmp_path / "inv.jsonl")
    with pytest.raises(NotADirectoryError):
        update_inventory(store, tmp_path / "typo", tags=False)
    assert store.inventory_root is None


def test_a_moved_library_is_adopted_on_request_and_a_symlinked_root_is_the_same(tmp_path):
    library = tmp_path / "lib"
    library.mkdir()
    (library / "a.wav").write_bytes(make_wav(b""))
    store = JsonlStore(tmp_path / "inv.jsonl")
    update_inventory(store, library, tags=False)
    alias = tmp_path / "alias"
    alias.symlink_to(library)
    update_inventory(store, alias, tags=False)  # the same folder: no refusal
    moved = tmp_path / "moved"
    library.rename(moved)
    with pytest.raises(inventory.InventoryRootError):
        update_inventory(store, moved, tags=False)
    rep = update_inventory(store, moved, tags=False, rebase_root=True)
    assert rep.pruned and store.inventory_root == os.path.realpath(moved)


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX permission bits")
def test_save_keeps_the_stores_file_mode(tmp_path):
    path = tmp_path / "inv.jsonl"
    store = JsonlStore(path)
    store.save()
    path.chmod(0o640)
    store.save()
    assert path.stat().st_mode & 0o777 == 0o640


def test_cli_refuses_another_folder_and_rebases_on_request(tmp_path, capsys):
    from foley.cli import main

    one, two = tmp_path / "one", tmp_path / "two"
    for d in (one, two):
        d.mkdir()
        (d / "a.wav").write_bytes(make_wav(b""))
    store = str(tmp_path / "inv.jsonl")
    assert main(["inventory", str(one), "--store", store, "--no-tags"]) == 0
    assert main(["inventory", str(two), "--store", store, "--no-tags"]) == 2
    assert "built from" in capsys.readouterr().err
    assert main(["inventory", str(two), "--store", store, "--no-tags", "--rebase-root"]) == 0
    assert main(["inventory", str(tmp_path / "typo"), "--store", store, "--no-tags"]) == 2
    assert JsonlStore(store).inventory_root == os.path.realpath(two)


def test_a_store_saved_before_roots_were_recorded_is_adopted_only_by_its_own_folder(library, tmp_path):
    path = tmp_path / "old.jsonl"
    store = JsonlStore(path)
    update_inventory(store, library, tags=False)
    store.inventory_root = None  # as saved before roots existed
    store.save()
    other = tmp_path / "other"
    other.mkdir()
    (other / "z.wav").write_bytes(make_wav(b""))
    with pytest.raises(inventory.InventoryRootError):
        update_inventory(JsonlStore(path), other, tags=False)
    legacy = JsonlStore(path)
    update_inventory(legacy, library, tags=False)  # its own folder: adopted
    assert legacy.inventory_root == os.path.realpath(library)


def test_hash_shared_refuses_another_folder_and_a_bad_header_is_a_value_error(library, tmp_path):
    store = JsonlStore(tmp_path / "inv.jsonl")
    update_inventory(store, library, tags=False)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(inventory.InventoryRootError):
        inventory.hash_shared(store, other)
    (tmp_path / "bad.jsonl").write_text('{"_inventory": {"root": 3}}\n')
    with pytest.raises(ValueError):
        JsonlStore(tmp_path / "bad.jsonl")
