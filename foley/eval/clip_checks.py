"""The per-clip scorers ``foley.generate`` can run on each stored clip: one table (#277).

Each :class:`ClipCheck` is a model that scores one clip on its own (no reference set,
no prompt), run in its own interpreter: Audiobox Aesthetics (``aesthetics=``,
:mod:`foley.eval.aesthetics`) and PAM (``pam=``, :mod:`foley.eval.pam`). ``generate``
resolves the ones asked for before it spends anything, then records each verdict in
``qc[name]`` and a note, the same way for all of them: a record, never a quarantine,
``unchecked`` with a scrubbed reason when it cannot run. A new scorer is a row here
plus its keyword on ``generate`` (and ``foley.generate``), which hands it to the table.

>>> sorted(clip_checks())
['aesthetics', 'pam']
>>> resolve_clip_scorers({"aesthetics": None, "pam": False})
{}
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Optional

__all__ = ["ClipCheck", "clip_checks", "resolve_clip_scorers"]


@dataclass(frozen=True)
class ClipCheck:
    """One per-clip scorer ``generate`` can run.

    Attributes:
        name: The ``generate`` keyword, and the ``qc`` key its verdict is stored under.
        resolve: ``option -> scorer | None``; raises for a bad value or a missing
            interpreter (so before anything is paid for).
        verdict: ``(audio_bytes, *, scorer) -> dict``; never raises.
        note_for: ``verdict -> str | None``, the candidate note.
        duplicate_note: The note when a duplicate's stored twin already has a verdict.
    """

    name: str
    resolve: Callable
    verdict: Callable
    note_for: Callable[[dict], Optional[str]]
    duplicate_note: str


def clip_checks() -> "dict[str, ClipCheck]":
    """The per-clip scorers, by ``generate`` keyword (imported on use: none is loaded
    unless asked for)."""
    from . import aesthetics, pam

    return {
        "aesthetics": ClipCheck(
            "aesthetics",
            aesthetics.resolve_aesthetics,
            aesthetics.aesthetics_verdict,
            aesthetics.note_for,
            aesthetics.DUPLICATE_NOTE,
        ),
        "pam": ClipCheck(
            "pam", pam.resolve_pam, pam.pam_verdict, pam.note_for, pam.DUPLICATE_NOTE
        ),
    }


def resolve_clip_scorers(options: "Mapping[str, object]") -> "dict[str, object]":
    """``{name: scorer}`` for each option asked for (``None`` and ``False`` are not).

    Raises:
        KeyError: For a name that is not a :func:`clip_checks` row.
        FileNotFoundError, TypeError: As the check's ``resolve`` does.
    """
    asked = {name: v for name, v in options.items() if v is not None and v is not False}
    if not asked:
        return {}
    checks = clip_checks()
    return {name: checks[name].resolve(value) for name, value in asked.items()}
