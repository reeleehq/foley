"""foley.dataset.synthesize (#321): offline only (the procedural pyfxr source and fake generators)."""

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("numpy")
pytest.importorskip("soundfile")

import foley.dataset as ds  # noqa: E402
from foley.base import LicenseRecord  # noqa: E402
from foley.cost import BudgetExceeded, authorize  # noqa: E402
from foley.sources.base import generated_license  # noqa: E402


def _lic(license_id="procedural-free"):
    return generated_license(source="fake", license_id=license_id, generator_model="m",
                             generation_prompt="p", ai_generated=False)


class FakeGen:
    """A generate_fn: canned bytes, a priced call that goes through the run's budget."""

    def __init__(self, *, usd=0.0, license_id="procedural-free"):
        self.calls, self.usd, self.license_id = [], usd, license_id

    def __call__(self, prompt, *, backend, store, seed=None, **kw):
        assert store is False
        authorize(self.usd, what=f"fake {prompt}")
        self.calls.append((prompt, seed))
        sound = SimpleNamespace(id=f"s{len(self.calls)}", license=_lic(self.license_id),
                                qc={"duration_s": 2.0, "status": "pass"})
        return SimpleNamespace(sound=sound, audio_bytes=b"fLaC" + prompt.encode(),
                               cost_actual_usd=self.usd, cost_estimate_usd=self.usd)


def _spec(**kw):
    return ds.DatasetSpec(prompts={"laser": ["laser zap"], "coin": ["coin pickup"]}, seeds=(1, 2), **kw)


def _manifest(out):
    return [json.loads(l) for l in (out / "manifest.jsonl").read_text().splitlines()]


def test_the_real_offline_backend_makes_a_dataset_with_its_audit_trail(tmp_path, fake_embedder):
    from foley.index import MemoryIndex, SoundLibrary

    idx = MemoryIndex(dim=fake_embedder.dim)
    lib = SoundLibrary(sounds={}, meta={}, vindex=idx, kindex=idx, embedder=fake_embedder)
    spec = ds.DatasetSpec(prompts={"laser": ["laser zap"]}, seeds=(1, 2), budget_usd=0.0)
    report = ds.synthesize(spec, tmp_path, generate_kwargs={"library": lib, "check_prompt": False})
    errors = tmp_path / "errors.jsonl"
    assert report.made == 2 and report.stopped is None and report.spent_usd == 0.0, errors.read_text() if errors.exists() else ""
    rows = _manifest(tmp_path)
    assert {r["status"] for r in rows} == {"ok"}
    assert all((tmp_path / r["file"]).read_bytes()[:4] == b"fLaC" for r in rows)
    assert LicenseRecord.from_dict(rows[0]["license"]).license_id == "procedural-free"
    assert list((tmp_path / "terms").glob("pyfxr-*.json"))
    for name in ("ATTRIBUTION.md", "DATASHEET.md", "report.json"):
        assert (tmp_path / name).exists()
    assert report.synthetic_share == {"laser": 1.0}


def test_a_second_run_is_idempotent_and_an_interrupted_one_resumes(tmp_path):
    gen = FakeGen()
    ds.synthesize(_spec(), tmp_path, generate_fn=gen)
    assert len(gen.calls) == 4
    again = ds.synthesize(_spec(), tmp_path, generate_fn=gen)
    assert len(gen.calls) == 4 and again.skipped_done == 4 and again.made == 0
    # a lost file is made again; the others are not
    next(tmp_path.rglob("*.flac")).unlink()
    ds.synthesize(_spec(), tmp_path, generate_fn=gen)
    assert len(gen.calls) == 5


def test_the_budget_is_a_hard_stop_and_a_resume_continues(tmp_path):
    gen = FakeGen(usd=0.4)
    report = ds.synthesize(_spec(budget_usd=1.0), tmp_path, generate_fn=gen)
    assert report.stopped == "budget" and report.made == 2 and len(gen.calls) == 2
    assert report.spent_usd <= 1.0
    assert (tmp_path / "errors.jsonl").exists()
    # more budget: only the missing clips are made
    more = ds.synthesize(_spec(budget_usd=1.0), tmp_path, generate_fn=gen)
    assert more.skipped_done == 2 and more.made == 2 and more.stopped is None


def test_an_unknown_cost_stops_the_run_unless_approved(tmp_path):
    gen = FakeGen(usd=None)
    report = ds.synthesize(_spec(), tmp_path, generate_fn=gen)
    assert report.stopped == "budget" and report.made == 0


def test_clips_whose_licence_cannot_serve_training_are_refused_and_not_written(tmp_path):
    gen = FakeGen(license_id="Stability-Community")
    report = ds.synthesize(_spec(), tmp_path, generate_fn=gen)
    assert report.refused == 4 and report.made == 0
    rows = _manifest(tmp_path)
    assert {r["status"] for r in rows} == {"refused"} and all(r["reason"] for r in rows)
    assert not list(tmp_path.rglob("*.flac"))
    # ...and the same clips pass when the caller declares a use the licence serves
    from foley.base import IntendedUse

    ok = ds.synthesize(_spec(intended_use=IntendedUse(will_train=False)), tmp_path / "b", generate_fn=gen)
    assert ok.made == 4 and ok.refused == 0


def test_per_class_seconds_stops_a_class_not_the_run(tmp_path):
    gen = FakeGen()
    report = ds.synthesize(_spec(per_class_seconds={"laser": 2.0}), tmp_path, generate_fn=gen)
    assert report.seconds_by_class == {"laser": 2.0, "coin": 4.0}


def test_a_failing_clip_is_logged_and_retried_next_run(tmp_path):
    state = {"fail": True}

    def flaky(prompt, **kw):
        if state["fail"] and "zap" in prompt:
            raise RuntimeError("quarantined")
        return FakeGen()(prompt, **kw)

    report = ds.synthesize(_spec(), tmp_path, generate_fn=flaky)
    assert report.failed == 2 and report.made == 2
    state["fail"] = False
    assert ds.synthesize(_spec(), tmp_path, generate_fn=flaky).made == 2


def test_workers_make_the_same_dataset(tmp_path):
    report = ds.synthesize(_spec(), tmp_path, generate_fn=FakeGen(), workers=3)
    assert report.made == 4 and len(_manifest(tmp_path)) == 4


def test_synthetic_share_counts_declared_real_audio(tmp_path):
    report = ds.synthesize(_spec(real_seconds={"laser": 4.0}), tmp_path, generate_fn=FakeGen())
    assert report.synthetic_share == {"laser": 0.5, "coin": 1.0}


def test_request_ids_follow_the_request_not_the_order():
    a = ds.ClipRequest("c", "p", "b", 1)
    assert a.id == ds.ClipRequest("c", "p", "b", 1).id != ds.ClipRequest("c", "p", "b", 2).id
