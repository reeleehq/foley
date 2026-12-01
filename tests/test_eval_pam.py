"""Per-clip PAM quality scores, run in an msclap interpreter — ``foley.eval.Pam`` (#262).

Hermetic tests inject a runner that records the spec and writes an answer; the clip
windowing of the shared driver's ``pam`` task (PAM's ``process_audio``) is tested directly when torch is
importable. The real run needs an interpreter with ``msclap`` installed, named by
``$FOLEY_TEST_PAM_PYTHON``; it downloads the 690 MB CLAP 2023 checkpoint once (set
``HF_HOME`` to choose where).
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("soundfile")

from foley.eval import Pam, PamScore  # noqa: E402
from foley.eval.external_toolkit import DRIVER  # noqa: E402
from foley.eval.pam import PAM_PROMPTS, PAM_PYTHON_ENV  # noqa: E402

SR = 16_000


def _tone(seconds=1.0, *, freq=440.0, amp=0.5, sr=SR):
    t = np.arange(int(sr * seconds)) / sr
    return amp * np.sin(2 * np.pi * freq * t)


class _Runner:
    """Records the spec PAM would get and writes ``answer`` (default: one row a clip)."""

    def __init__(self, answer=None, *, returncode=0, stderr="Traceback: boom"):
        self.answer, self.returncode, self.stderr = answer, returncode, stderr
        self.cmd = self.spec = None

    def __call__(self, cmd, **kw):
        self.cmd, self.spec, self.kw = cmd, json.loads(cmd[-1]), kw
        answer = self.answer or {
            "scores": [
                {"score": 0.1 * i, "segments": [0.1 * i]}
                for i, _ in enumerate(self.spec["clips"], start=1)
            ],
            "model": "microsoft/msclap:CLAP_weights_2023.pth",
            "version": "1.3.4",
        }
        if self.returncode == 0:
            Path(self.spec["out"]).write_text(json.dumps(answer), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, self.returncode, "", self.stderr)


def test_scores_each_clip_in_order_with_its_stamp():
    run = _Runner()
    scores = Pam(python=sys.executable, runner=run)([_tone(), _tone(0.5)], sr=SR)
    assert [s.score for s in scores] == [0.1, 0.2]
    assert scores[0] == PamScore(
        score=0.1, segments=(0.1,), model="microsoft/msclap:CLAP_weights_2023.pth",
        version="1.3.4",
    )  # fmt: skip
    assert scores[0].to_dict()["pam"] == 0.1 and scores[0].toolkit == "msclap"
    assert run.cmd[:3] == [sys.executable, "-I", str(DRIVER)]
    assert (run.spec["task"], run.spec["toolkit"]) == ("pam", "msclap")
    assert [Path(c).name for c in run.spec["clips"]] == [
        "clip00001.wav",
        "clip00002.wav",
    ]
    assert run.spec["prompts"] == list(PAM_PROMPTS)
    assert (run.spec["checkpoint"], run.spec["batch_size"], run.spec["device"]) == (
        None, 10, "cpu",
    )  # fmt: skip


def test_options_reach_the_driver():
    run = _Runner()
    pam = Pam(python=sys.executable, checkpoint="/w/clap.pth", prompts=("good", "bad"),
              batch_size=3, device="mps", env={"HF_HOME": "/hf"}, runner=run)  # fmt: skip
    pam([_tone()], sr=SR)
    assert run.spec["checkpoint"] == "/w/clap.pth"
    assert (run.spec["prompts"], run.spec["batch_size"]) == (["good", "bad"], 3)
    assert run.spec["device"] == "mps" and run.kw["env"]["HF_HOME"] == "/hf"
    with pytest.raises(ValueError, match="at least two prompts"):
        Pam(prompts=("only one",))
    with pytest.raises(ValueError, match="batch_size must be at least 1"):
        Pam(batch_size=0)


@pytest.mark.parametrize(
    "clip, match",
    [
        (np.zeros(0), "empty"),
        (np.array([0.0, np.nan, 0.0]), "NaN or infinite"),
        (np.zeros((2, SR)), "channel-first|not \\(frames,\\)"),
    ],
)
def test_refuses_bad_clips_before_running(clip, match):
    run = _Runner()
    with pytest.raises(ValueError, match=match):
        Pam(python=sys.executable, runner=run)([clip], sr=SR)
    assert run.cmd is None


def test_needs_a_clip_and_an_answer_per_clip():
    with pytest.raises(ValueError, match="at least one clip"):
        Pam(python=sys.executable, runner=_Runner())([], sr=SR)
    short = _Runner({"scores": [], "model": "m", "version": "v"})
    with pytest.raises(RuntimeError, match="scored 0 of 1 clips"):
        Pam(python=sys.executable, runner=short)([_tone()], sr=SR)


def test_missing_interpreter_names_the_variable_and_install(monkeypatch):
    monkeypatch.delenv(PAM_PYTHON_ENV, raising=False)
    with pytest.raises(FileNotFoundError, match=PAM_PYTHON_ENV) as err:
        Pam()([_tone()], sr=SR)
    assert "uv pip install" in str(err.value) and "msclap" in str(err.value)


def test_a_failed_run_says_what_to_do():
    run = _Runner(returncode=1, stderr="ModuleNotFoundError: No module named 'msclap'")
    with pytest.raises(RuntimeError, match="has no msclap. Install"):
        Pam(python=sys.executable, runner=run)([_tone()], sr=SR)


def _driver():
    spec = importlib.util.spec_from_file_location("toolkit_driver", DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # stdlib only at module level
    return module


def test_driver_windows_like_pam():
    torch = pytest.importorskip("torch")
    driver = _driver()
    assert set(driver.TASKS) == {"fidelity", "aesthetics", "pam"}
    windows = driver._pam_windows
    short = windows(torch.arange(3.0), 7)  # tiled to one window
    assert short.tolist() == [[0, 1, 2, 0, 1, 2, 0]]
    exact = windows(torch.arange(14.0), 7)  # whole windows only
    assert exact.shape == (2, 7)
    longer = windows(torch.arange(16.0), 7)  # whole windows + the last 7 samples
    assert longer.shape == (3, 7) and longer[-1].tolist() == list(range(9, 16))


def _fake_msclap(monkeypatch, keys):
    """Fake ``transformers`` and ``msclap`` whose CLAP model has the parameters ``keys``;
    returns the list of the ``AutoModel`` each wrapper saw while it was built."""
    import types

    seen = []
    transformers = types.ModuleType("transformers")
    transformers.AutoConfig = transformers.AutoModel = object
    clap_module = types.ModuleType("msclap.models.clap")
    clap_module.AutoModel = "real AutoModel"

    class CLAPWrapper:
        model_repo, model_name = "microsoft/msclap", {"2023": "CLAP_weights_2023.pth"}

        def __init__(self, model_fp, version):
            seen.append(clap_module.AutoModel)
            self.clap = types.SimpleNamespace(state_dict=lambda: dict.fromkeys(keys))

    wrapper_module = types.ModuleType("msclap.CLAPWrapper")
    wrapper_module.CLAPWrapper = CLAPWrapper
    modules = {
        "transformers": transformers,
        "msclap": types.ModuleType("msclap"),
        "msclap.CLAPWrapper": wrapper_module,
        "msclap.models": types.ModuleType("msclap.models"),
        "msclap.models.clap": clap_module,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    return seen, clap_module


def test_driver_refuses_a_checkpoint_that_leaves_a_gpt2_weight_unset(
    monkeypatch, tmp_path
):
    torch = pytest.importorskip("torch")
    pytest.importorskip("huggingface_hub")
    keys = ["audio_encoder.base.w", "caption_encoder.base.wte.weight"]
    seen, clap_module = _fake_msclap(monkeypatch, keys)
    full, partial = tmp_path / "full.pth", tmp_path / "partial.pth"
    torch.save({"model": {k: torch.zeros(1) for k in keys}}, full)
    torch.save({"model": {keys[0]: torch.zeros(1)}}, partial)
    load_clap = _driver()._load_clap
    wrapper, checkpoint = load_clap(str(full))
    assert checkpoint == str(full)
    with pytest.raises(RuntimeError, match="leaves 1 parameters unset.*wte"):
        load_clap(str(partial))
    # GPT-2 was built from its config during each load, and msclap's AutoModel restored
    assert all(hasattr(m, "from_pretrained") for m in seen) and len(seen) == 2
    assert clap_module.AutoModel == "real AutoModel"


@pytest.mark.skipif(
    not os.environ.get("FOLEY_TEST_PAM_PYTHON"),
    reason="set FOLEY_TEST_PAM_PYTHON to an interpreter with msclap installed",
)
def test_real_pam_ranks_a_tone_above_noise():
    sr = 48_000
    tone = _tone(3.0, sr=sr)
    noise = np.clip(0.3 * np.random.default_rng(0).standard_normal(3 * sr), -1, 1)
    long_tone = _tone(10.0, sr=sr)
    pam = Pam(python=os.environ["FOLEY_TEST_PAM_PYTHON"])
    t, n, s, stereo, long = pam(
        [tone, noise, np.zeros(3 * sr), np.stack([tone, tone], axis=1), long_tone],
        sr=sr,
    )
    assert all(0.0 <= x.score <= 1.0 for x in (t, n, s, stereo, long))
    assert t.score > n.score and n.score < 0.2
    assert stereo.score == pytest.approx(t.score, abs=1e-4)
    assert len(long.segments) == 2 and len(t.segments) == 1
    assert t.version and t.model.endswith("CLAP_weights_2023.pth")


# ---- generate(pam=) (#277): a mocked scorer, no msclap, no model download ----

from foley.eval import pam_verdict  # noqa: E402
from foley.eval.pam import DUPLICATE_NOTE, note_for, resolve_pam  # noqa: E402
from foley.index import MemoryIndex, SoundLibrary  # noqa: E402
from foley.sources.stable_audio.adapter import StableAudioAdapter  # noqa: E402

from ._fakes import FakePipeline, fake_generator  # noqa: E402


@pytest.fixture
def library(fake_embedder):
    idx = MemoryIndex(dim=fake_embedder.dim)
    return SoundLibrary(sounds={}, meta={}, vindex=idx, kindex=idx, embedder=fake_embedder)


def _adapter():
    return StableAudioAdapter(pipeline=FakePipeline(), make_generator=fake_generator)


class _Scorer:
    """A PAM stand-in: answers ``value`` per clip, counts its calls."""

    def __init__(self, value=0.68, *, floor=None):
        self.value, self.floor, self.calls = value, floor, 0

    def __call__(self, wavs, *, sr):
        self.calls += 1
        return [PamScore(score=self.value, segments=(self.value,), model="m", version="v") for _ in wavs]


def test_pam_verdict_records_flags_or_says_why_not():
    from foley.audio import encode

    clip = encode(_tone(), SR)
    assert pam_verdict(clip, scorer=_Scorer())["status"] == "scored"
    assert pam_verdict(clip, scorer=_Scorer(0.9, floor=0.5))["status"] == "ok"
    low = pam_verdict(clip, scorer=_Scorer(0.04, floor=0.5))
    assert low["status"] == "low" and low["floor"] == 0.5 and "LOW" in note_for(low)
    nan = pam_verdict(clip, scorer=_Scorer(float("nan"), floor=0.5))
    assert nan["status"] == "low" and nan["pam"] is None and json.dumps(nan)

    def boom(wavs, *, sr):
        raise RuntimeError("model exploded at /home/someone/venvs/pam/x.py")

    bad = pam_verdict(clip, scorer=boom)
    assert bad["status"] == "unchecked" and "/home/someone" not in bad["reason"]
    assert note_for(bad).startswith("pam: unchecked")


def test_resolve_pam(monkeypatch):
    assert resolve_pam(None) is None and resolve_pam(False) is None
    monkeypatch.delenv(PAM_PYTHON_ENV, raising=False)
    with pytest.raises(FileNotFoundError, match=PAM_PYTHON_ENV):
        resolve_pam(True)
    scorer = _Scorer()
    assert resolve_pam(scorer) is scorer
    with pytest.raises(TypeError, match="pam= takes"):
        resolve_pam("yes")
    for bad in (2, -0.1, True, float("nan")):
        with pytest.raises(ValueError, match="floor"):
            Pam(python=sys.executable, floor=bad)


def test_generate_records_pam_beside_aesthetics_on_the_stored_clip(library):
    import foley
    from foley.eval import AestheticsScore

    def aes(wavs, *, sr):
        return [AestheticsScore(axes={a: 5.0 for a in ("CE", "CU", "PC", "PQ")}, model="m", version="v")]

    cand = foley.generate("a wooden door creak", backend="stable_audio", library=library,
                          adapter=_adapter(), pam=_Scorer(0.04, floor=0.5), aesthetics=aes)  # fmt: skip
    verdict = cand.sound.qc["pam"]
    assert verdict["status"] == "low" and verdict["pam"] == 0.04
    assert library[cand.sound.id].qc["pam"] == verdict  # on the stored record
    assert cand.sound.qc["aesthetics"]["status"] == "scored"  # both, independently
    assert len(library) == 1  # flagged, never quarantined


def test_a_failing_pam_never_breaks_a_paid_generate(library):
    import foley

    def boom(wavs, *, sr):
        raise RuntimeError("model exploded")

    cand = foley.generate("creak", backend="stable_audio", library=library,
                          adapter=_adapter(), pam=boom)  # fmt: skip
    assert cand.sound.qc["pam"]["status"] == "unchecked" and len(library) == 1


def test_pam_true_without_an_interpreter_fails_before_the_spend(library, monkeypatch):
    import foley

    monkeypatch.delenv(PAM_PYTHON_ENV, raising=False)
    pipeline = FakePipeline()
    adapter = StableAudioAdapter(pipeline=pipeline, make_generator=fake_generator)
    with pytest.raises(FileNotFoundError, match=PAM_PYTHON_ENV):
        foley.generate("creak", backend="stable_audio", library=library, adapter=adapter, pam=True)
    assert pipeline.calls == [] and len(library) == 0  # refused before the generation


def test_a_duplicate_scores_its_unscored_twin_once_per_scorer(library):
    import foley

    first = foley.generate("creak", backend="stable_audio", library=library,
                           adapter=_adapter(), seed=7)  # fmt: skip
    scorer = _Scorer()
    again = foley.generate("creak", backend="stable_audio", library=library,
                           adapter=_adapter(), seed=7, pam=scorer)  # fmt: skip
    assert again.sound.id == first.sound.id and scorer.calls == 1
    assert library[first.sound.id].qc["pam"]["status"] == "scored"
    report = foley.sources.generate("creak", backend="stable_audio", library=library,
                                    adapter=_adapter(), seed=7, pam=scorer)  # fmt: skip
    assert scorer.calls == 1 and DUPLICATE_NOTE in report.results[0].notes


def test_generate_without_pam_records_nothing(library):
    import foley

    cand = foley.generate("creak", backend="stable_audio", library=library, adapter=_adapter())
    assert "pam" not in (cand.sound.qc or {})
