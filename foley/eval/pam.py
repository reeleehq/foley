"""Per-clip, reference-free audio quality from PAM, run in an ``msclap`` interpreter (#262).

PAM (Deshmukh et al., "PAM: Prompting Audio-Language Models for Audio Quality
Assessment", Interspeech 2024, arXiv:2402.00282, `soham97/PAM
<https://github.com/soham97/PAM>`_) scores one clip with no reference set: it asks
Microsoft's CLAP 2023 audio-language model which of two antonym prompts fits the clip
better, and the score is the softmax probability of the first one,
``"the sound is clear and clean."`` against ``"the sound is noisy and with artifacts."``
(:data:`PAM_PROMPTS`). So it is in ``[0, 1]``, higher is cleaner. Clips are scored in
7 s windows at 44.1 kHz (the model's own config); a clip's score is its windows' mean.

PAM is a research repository, not a package; its model is the one the ``msclap``
package ships (MIT, on PyPI, maintained by Microsoft). ``msclap`` pins ``numpy<2`` and
brings its own torch, so :class:`Pam` is an
:class:`~foley.eval.external_toolkit.ExternalToolkit`: :mod:`foley.eval.toolkit_driver`
runs its ``pam`` task in msclap's interpreter, as it runs fadtk, kadtk and Audiobox
Aesthetics::

    pam = Pam(python="~/venvs/pam/bin/python")  # or $FOLEY_PAM_PYTHON
    tone, noise = pam([tone_wav, noise_wav], sr=48000)
    tone.score      # 0.68 (a 3 s 440 Hz sine); noise.score 0.04 (white noise)

It scores any set of clips eval-side, and ``generate(pam=True)`` records it per stored
clip (#277), as ``generate(aesthetics=)`` records Audiobox Aesthetics:
:func:`pam_verdict` turns a score into the JSON-safe ``qc['pam']`` (``scored``, or
``ok`` / ``low`` against an optional :attr:`Pam.floor`, or ``unchecked`` with a
scrubbed reason) and never raises. It is a record, not a gate: no floor is calibrated
for SFX (a tone scores 0.68, white noise 0.04, digital silence 0.35, see
``misc/docs/fidelity.md``), so silence is not caught, and Tier-0 QC stays the gate.

Licences: PAM's and msclap's code are MIT; the CLAP weights
(``microsoft/msclap``, ``CLAP_weights_2023.pth``, 690 MB) are tagged MS-PL on Hugging
Face; the GPT-2 tokenizer files it fetches (3 MB) are MIT. The scores are metadata about
a clip, so they do not change its licence.
"""

from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Optional, Sequence

from .external_toolkit import (
    LOW,
    OK,
    SCORED,
    UNCHECKED,
    ExternalToolkit,
    clip_verdict,
    publishable_reason,
    write_set,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from numpy import ndarray

__all__ = [
    "PAM_PROMPTS",
    "PAM_PYTHON_ENV",
    "Pam",
    "PamScore",
    "note_for",
    "pam_verdict",
    "resolve_pam",
]

#: PAM's antonym prompts; the score is the probability of the first.
PAM_PROMPTS: "tuple[str, ...]" = (
    "the sound is clear and clean.",
    "the sound is noisy and with artifacts.",
)

#: The environment variable naming msclap's interpreter when ``python=`` is not given.
PAM_PYTHON_ENV = "FOLEY_PAM_PYTHON"

#: Install hint.
PAM_INSTALL = (
    "uv venv ~/venvs/pam --python 3.11 && "
    "uv pip install --python ~/venvs/pam/bin/python msclap; "
    f"then Pam(python='~/venvs/pam/bin/python') or set {PAM_PYTHON_ENV}"
)

#: 7 s windows a forward pass (PAM's ``run.py`` batches 10 files).
PAM_BATCH_SIZE = 10


@dataclass(frozen=True)
class PamScore:
    """One clip's PAM score, its per-window scores, and the model and toolkit version."""

    score: float
    segments: "tuple[float, ...]"
    model: str
    version: str
    toolkit: str = field(default="msclap")

    def to_dict(self) -> dict:
        """The score, the window scores and the stamp as one JSON-safe dict."""
        return {
            "pam": self.score,
            "segments": list(self.segments),
            "model": self.model,
            "toolkit": self.toolkit,
            "version": self.version,
        }


class Pam(ExternalToolkit):
    """Per-clip PAM scores computed by ``msclap`` in a separate interpreter.

    Args: those of :class:`~foley.eval.external_toolkit.ExternalToolkit` (``python``,
    default ``$FOLEY_PAM_PYTHON``; ``env``, e.g. ``{"HF_HOME": ...}`` to choose where
    the weights go; ``timeout``; ``runner``), plus:
        checkpoint: A local ``CLAP_weights_2023.pth`` (default: downloaded once into the
            interpreter's ``HF_HOME``).
        prompts: The prompts, the clean one first (default :data:`PAM_PROMPTS`; others
            give a PAM-style score, not PAM's).
        batch_size: Windows a forward pass.
        device: Where the model runs (``'cpu'``, ``'cuda'``, ``'mps'``).
        floor: The lowest acceptable score in ``[0, 1]``, read by :func:`pam_verdict`
            (a clip below it is flagged ``low``, never quarantined). Default none: the
            verdict only records (no floor is calibrated for SFX).
    """

    toolkit = "msclap"
    python_env = PAM_PYTHON_ENV
    install = PAM_INSTALL
    isolation_reason = "it pins numpy<2 and brings its own torch"

    def __init__(
        self,
        *,
        checkpoint: Optional[str] = None,
        prompts: "Sequence[str]" = PAM_PROMPTS,
        batch_size: int = PAM_BATCH_SIZE,
        device: str = "cpu",
        floor: Optional[float] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.floor = _check_floor(floor)
        if len(prompts) < 2:
            raise ValueError("PAM needs at least two prompts, the clean one first")
        if batch_size < 1:
            raise ValueError(f"batch_size must be at least 1, not {batch_size}")
        self.checkpoint, self.prompts = checkpoint, tuple(prompts)
        self.batch_size, self.device = batch_size, device

    def check_clip(self, clip: "ndarray", *, sr: int, name: str) -> None:
        """Refuse an empty clip, or one with a NaN or infinite sample.

        A short clip is scored: PAM tiles it to one 7 s window.
        """
        import numpy as np

        if not len(clip):
            raise ValueError(f"clip {name} is empty")
        if not np.isfinite(clip).all():
            raise ValueError(f"clip {name} has NaN or infinite samples")

    def __call__(self, wavs: Iterable["ndarray"], *, sr: int) -> "list[PamScore]":
        """One :class:`PamScore` per clip of ``wavs``, in order.

        Clips are ``(frames,)`` or ``(frames, channels)`` arrays (mixed to mono).

        Raises:
            FileNotFoundError: If no interpreter is given or found.
            RuntimeError: If msclap fails, or answers for another number of clips.
            ValueError: If there is no clip, or a clip has another layout, is empty or
                is not finite.
        """
        python = self.resolve_python()  # before any file is written
        with tempfile.TemporaryDirectory(prefix="foley-pam-") as tmp:
            clips, out = Path(tmp) / "clips", Path(tmp) / "out.json"
            n = write_set(wavs, sr, clips, prefix="clip", check=self.check_clip)
            if not n:
                raise ValueError("PAM needs at least one clip")
            spec = {
                "task": "pam",
                "clips": [str(p) for p in sorted(clips.glob("*.wav"))],
                "checkpoint": self.checkpoint,
                "prompts": list(self.prompts),
                "batch_size": self.batch_size,
                "device": self.device,
            }
            answer = self.run_driver(
                spec,
                python=python,
                out=out,
                cwd=Path(tmp),
                what=f"{type(self).__name__} ({self.toolkit})",
            )
        rows = answer["scores"]
        if len(rows) != n:
            raise RuntimeError(f"PAM scored {len(rows)} of {n} clips")
        model, version = str(answer.get("model")), str(answer.get("version", "unknown"))
        return [
            PamScore(
                score=float(row["score"]),
                segments=tuple(float(s) for s in row["segments"]),
                model=model,
                version=version,
            )
            for row in rows
        ]


def _check_floor(floor) -> Optional[float]:
    if floor is None:
        return None
    if isinstance(floor, bool):
        raise ValueError(f"a PAM floor is a probability in [0, 1], not {floor!r}")
    floor = float(floor)
    if not 0.0 <= floor <= 1.0:
        raise ValueError(f"a PAM floor is a probability in [0, 1], not {floor}")
    return floor


def _finite_or_none(value) -> Optional[float]:
    value = float(value)
    return value if math.isfinite(value) else None


def _scored(score, floor: Optional[float]) -> dict:
    """The verdict of one score (raises on a malformed one)."""
    pam = _finite_or_none(score.score)  # NaN -> None
    if floor is None:
        status = SCORED
    else:
        status = LOW if pam is None or pam < floor else OK
    result = {
        "status": status,
        "pam": pam,
        "segments": [_finite_or_none(s) for s in score.segments],
        "model": str(score.model),
        "toolkit": str(score.toolkit),
        "version": str(score.version),
    }
    if floor is not None:
        result["floor"] = floor
    return result


def pam_verdict(audio_bytes: bytes, *, scorer) -> dict:
    """Score ``audio_bytes`` with ``scorer`` and compare with its ``floor``; never raises.

    Returns:
        A strict-JSON dict: ``status`` (``scored`` | ``ok`` | ``low`` | ``unchecked``),
        and ``pam`` (``None`` when not finite), its window ``segments``, ``model``,
        ``toolkit`` and ``version`` when scored, plus ``floor`` when the scorer has one;
        or a short ``reason`` (no paths, no program output) when not scored.

    >>> import numpy as np
    >>> from foley.audio import encode
    >>> clip = encode(np.zeros(1600), 16000)
    >>> pam_verdict(clip, scorer=lambda wavs, *, sr: [])["reason"]
    'ValueError: the scorer returned 0 scores for 1 clip'
    >>> one = PamScore(score=0.68, segments=(0.68,), model="m", version="v")
    >>> pam_verdict(clip, scorer=lambda wavs, *, sr: [one])["status"]
    'scored'
    """
    try:  # a bad floor is refused before the model runs
        floor = _check_floor(getattr(scorer, "floor", None))
    except Exception as exc:  # noqa: BLE001 - an unusable scorer is "unchecked"
        return {"status": UNCHECKED, "reason": publishable_reason(exc)}
    return clip_verdict(
        audio_bytes, scorer=scorer, scored=lambda score, sc: _scored(score, floor)
    )


#: The note of a duplicate generation whose stored twin already has a PAM verdict.
DUPLICATE_NOTE = (
    "pam: unchecked (duplicate of a stored clip; its recorded verdict stands)"
)


def note_for(result: dict) -> Optional[str]:
    """The one-line candidate note for a :func:`pam_verdict` result."""
    status = result.get("status")
    if status == UNCHECKED:
        return f"pam: unchecked ({result.get('reason')})"
    if status not in (SCORED, OK, LOW):
        return None
    value = result.get("pam")
    shown = "n/a" if value is None else f"{value:.2f}"
    if status == LOW:
        return f"pam: LOW ({shown} < {result['floor']:g}); listen before using it"
    return f"pam: {status} ({shown})"


def resolve_pam(pam):
    """``generate(pam=)`` as a scorer: ``None``/``False`` none, ``True`` the default
    :class:`Pam` (its interpreter from ``$FOLEY_PAM_PYTHON``), a scorer
    (``(wavs, *, sr) -> [PamScore]``) as is.

    An external-toolkit scorer's interpreter is resolved here, so an explicit opt-in
    without one fails before anything is paid for.

    Raises:
        FileNotFoundError: If the scorer's interpreter is not given or not found.
        TypeError: For any other value.
    """
    if pam is None or pam is False:
        return None
    scorer = Pam() if pam is True else pam
    if not callable(scorer):
        raise TypeError(
            f"pam= takes True, False, None or a scorer, not {type(pam).__name__}"
        )
    if isinstance(scorer, ExternalToolkit):
        scorer.resolve_python()
    return scorer
