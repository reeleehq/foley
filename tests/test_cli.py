"""Tests for the ``foley`` CLI (``foley.cli``).

The CLI is a thin arg-parse -> facade dispatcher, so these tests monkeypatch the
facade functions and assert the translation (args -> the right call, exit code 0,
consent banner). No CLAP, no real data dir, no downloads are touched.
"""

import foley
from foley import cli


def test_parser_requires_a_subcommand(capsys):
    import pytest

    with pytest.raises(SystemExit):
        cli.main([])


def test_cli_demo_dispatches(monkeypatch, capsys):
    captured = {}

    def fake_demo(*, query, k):
        captured.update(query=query, k=k)
        return {"ingested": {"ingested": 6}, "top_hit": "abc", "caption": "rain"}

    monkeypatch.setattr(foley, "demo", fake_demo)
    assert cli.main(["demo", "--query", "rain", "-k", "2"]) == 0
    assert captured == {"query": "rain", "k": 2}
    assert "ingested" in capsys.readouterr().out


def test_cli_bootstrap_parses_rings_and_consent(monkeypatch, capsys):
    captured = {}

    def fake_bootstrap(**kw):
        captured.update(kw)
        return {}

    monkeypatch.setattr(foley, "bootstrap", fake_bootstrap)
    assert cli.main(["bootstrap", "--rings", "0,1", "--accept-ai-restricted"]) == 0
    assert captured["rings"] == (0, 1)
    assert captured["accept_ai_restricted"] is True
    assert captured["commercial_only"] is None  # default -> derived per ring
    # the consent banner is printed to stderr
    assert "CONSENT" in capsys.readouterr().err


def test_cli_bootstrap_no_commercial_filter(monkeypatch):
    captured = {}
    monkeypatch.setattr(foley, "bootstrap", lambda **kw: captured.update(kw) or {})
    assert cli.main(["bootstrap", "--corpora", "fsd50k", "--no-commercial-filter"]) == 0
    assert captured["corpora"] == ["fsd50k"]
    assert captured["commercial_only"] is False


def test_cli_search_dispatches(monkeypatch, capsys):
    from foley.base import Candidate, LicenseRecord, SoundRecord

    captured = {}

    def fake_search(query, **kw):
        captured.update(query=query, **kw)
        rec = SoundRecord(id="deadbeefcafe123", caption="thunder", license=LicenseRecord(source="t", license_id="CC0-1.0"))
        return [Candidate(sound=rec)]

    monkeypatch.setattr(foley, "search", fake_search)
    assert cli.main(["search", "storm", "-k", "5", "--commercial-ok"]) == 0
    assert captured["query"] == "storm"
    assert captured["k"] == 5
    assert captured["commercial_ok"] is True
    assert "thunder" in capsys.readouterr().out


def test_cli_missing_optional_dep_prints_hint_not_traceback(monkeypatch, capsys):
    # A bare `pip install foley` lacks the audio/CLAP extras; `foley demo` must
    # guide the user (exit 1 + install hint), not dump a raw ModuleNotFoundError.
    def boom(**kw):
        raise ModuleNotFoundError("No module named 'soundfile'", name="soundfile")

    monkeypatch.setattr(foley, "demo", boom)
    assert cli.main(["demo"]) == 1
    err = capsys.readouterr().err
    assert "soundfile" in err and "foley[audio]" in err


def test_cli_ingest_dispatches(monkeypatch, capsys):
    from foley.index.ingest import IngestReport

    captured = {}

    def fake_ingest(path, **kw):
        captured.update(path=path, **kw)
        return IngestReport(root=path)

    monkeypatch.setattr(foley, "ingest", fake_ingest)
    assert cli.main(["ingest", "/some/dir", "--license", "CC0-1.0", "--no-qc"]) == 0
    assert captured["path"] == "/some/dir"
    # the CLI passes the facade's `qc` param (which maps to ingest_one's do_qc);
    # test_bootstrap.test_ingest_facade_qc_kwarg_maps_to_do_qc is the real
    # (non-monkeypatched) integration check for that mapping.
    assert captured["qc"] is False
    # the asserted license_id is passed through; ingest_one resolves it per file (#55)
    assert captured["license"] == "CC0-1.0"


def test_inventory_verb_scans_into_a_store_and_hashes_shared_files(tmp_path, capsys):
    """`foley inventory`: scan_folder + update_inventory into a JSON-lines store (#337)."""
    import json
    import struct

    from foley.cli import main

    fmt = struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", 4) + bytes(4)
    wav = b"RIFF" + struct.pack("<I", len(body)) + body
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "a.wav").write_bytes(wav)
    (lib / "b.wav").write_bytes(wav)  # a byte-identical copy
    store = tmp_path / "inv.jsonl"
    assert main(["inventory", str(lib), "--store", str(store), "--no-tags", "--hash-shared"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["inventory"]["added"] == 2 and out["hash"]["duplicates"] == [["a.wav", "b.wav"]]
    assert len(store.read_text().splitlines()) == 3  # the root header and two rows
    assert main(["inventory", str(lib), "--store", str(store), "--no-tags"]) == 0
    assert json.loads(capsys.readouterr().out)["inventory"]["kept"] == 2
    assert main(["inventory", str(tmp_path / "nope"), "--store", str(store)]) == 2


def test_inventory_refuses_an_unwritable_or_damaged_store_before_scanning(tmp_path, capsys):
    from foley.cli import main

    lib = tmp_path / "lib"
    lib.mkdir()
    assert main(["inventory", str(lib), "--store", str(tmp_path / "nope" / "inv.jsonl")]) == 2
    assert "cannot write the store" in capsys.readouterr().err
    bad = tmp_path / "inv.jsonl"
    bad.write_text("{not json\n")
    assert main(["inventory", str(lib), "--store", str(bad)]) == 2
    assert "cannot read the store" in capsys.readouterr().err
    bad.write_text('{"size": 1}\n')  # a row without its path
    assert main(["inventory", str(lib), "--store", str(bad)]) == 2
    bad.write_text("[1]\n")  # JSON, but not a row
    assert main(["inventory", str(lib), "--store", str(bad)]) == 2
