"""Inter-rater reliability — Krippendorff's α + the judge-vs-human calibration guardrail.

Whatever judges foley's fit — humans or an LLM/audio-LM — you must **quantify agreement
before trusting the scores** (report 08 §2.3). This module is the numbers side of that
guardrail: Krippendorff's α, delegated to lacing (the most general reliability coefficient —
any number of raters, ordinal/graded labels, missing-data tolerant), reused for BOTH
human inter-rater reliability on the gold grades AND judge-vs-human calibration (the
model judge is just one more rater row). A model judge is only promoted to unattended
use once it reaches human-level agreement on a calibration slice.

Deterministic and lazy: ``lacing`` is imported inside the function that needs it, so
importing this module keeps ``import foley`` light. The alpha itself is lacing's, the one
implementation in the fleet (lacing#115); a PyPI ``krippendorff`` oracle cross-check
lives behind an opt-in test only.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Krippendorff's benchmark bands for a reliability coefficient (report 08 §2.3).
ALPHA_RELIABLE: float = 0.8
ALPHA_TENTATIVE: float = 0.667


def reliability_band(alpha: float) -> str:
    """Map an α (or κ) to Krippendorff's benchmark band.

    Args:
        alpha: A reliability coefficient in ``(-∞, 1]``.

    Returns:
        ``'reliable'`` (α ≥ 0.8), ``'tentative'`` (0.667 ≤ α < 0.8), else
        ``'revise-rubric'``.
    """
    if alpha >= ALPHA_RELIABLE:
        return "reliable"
    if alpha >= ALPHA_TENTATIVE:
        return "tentative"
    return "revise-rubric"


def krippendorff_alpha(
    reliability_data, *, level: str = "ordinal", value_domain=None
) -> float:
    """Krippendorff's α over ``(raters × units)`` ratings (``nan`` = missing).

    An adapter over :func:`lacing.quality.krippendorff_alpha`, the fleet's one
    implementation (lacing#115). ``α = 1 − D_o/D_e`` — 1 is perfect agreement, ~0 is
    chance, negative is systematic disagreement. Missing ratings are tolerated (units with
    < 2 ratings are dropped, no imputation).

    foley's own conventions, pinned by tests: the default level is ``'ordinal'`` (foley's
    0–3 grades), and where no unit has two ratings (or the data hold fewer than two
    distinct values) the result is ``1.0``, where lacing raises.

    Args:
        reliability_data: A 2-D array-like ``(raters × units)``; ``nan``, ``None`` or a
            masked cell = missing. Anything else than 2-D is a ``ValueError``.
        level: ``'ordinal'`` (default) | ``'nominal'`` | ``'interval'``.
        value_domain: Optional explicit value set. A rating outside it is refused
            (``ValueError``); a label unobserved by every rater changes nothing.

    Returns:
        α as a bare ``float`` (``1.0`` when there is no expected disagreement, ``D_e = 0``).
    """
    import numpy as np

    from lacing.quality import krippendorff_alpha as lacing_alpha

    # one normalisation for every 2-D array-like (a DataFrame, a list of lists, an
    # ndarray): None becomes nan, and a ragged or 1-D input is refused here
    # (a masked cell of a masked array is missing too)
    data = np.ma.filled(np.ma.asarray(reliability_data, dtype=float), np.nan)
    if data.size and data.ndim != 2:
        raise ValueError(
            f"reliability_data must be 2-D (raters x units), got {data.ndim}-D"
        )
    rows = [[None if np.isnan(v) else float(v) for v in row] for row in data]
    if value_domain is not None:
        domain = {float(v) for v in value_domain}
        stray = sorted({v for row in rows for v in row if v is not None} - domain)
        if stray:
            raise ValueError(f"ratings {stray[:3]} are outside value_domain")
    if level not in ("nominal", "ordinal", "interval"):
        raise ValueError(f"unknown level {level!r} (nominal|ordinal|interval)")
    units = len(rows[0]) if rows else 0
    pairable = any(sum(r[u] is not None for r in rows) >= 2 for u in range(units))
    if not pairable:
        return 1.0
    return float(lacing_alpha(rows, distance=level))


def percent_agreement(reliability_data) -> float:
    """Raw pairwise percent agreement, reported ALONGSIDE α (report 08 §2.3).

    On foley's skewed 'most candidates irrelevant' label distribution a chance-corrected
    α can look pessimistic, so the uncorrected agreement is co-reported for context.

    Args:
        reliability_data: A 2-D array-like ``(raters × units)``; ``nan`` = missing.

    Returns:
        The fraction of same-unit rater pairs that agree (``0.0`` if no pairs).
    """
    import numpy as np

    # (a masked cell of a masked array is missing too)
    data = np.ma.filled(np.ma.asarray(reliability_data, dtype=float), np.nan)
    agree = 0.0
    total = 0.0
    for u in range(data.shape[1]):
        present = data[:, u]
        present = present[~np.isnan(present)]
        m = len(present)
        if m < 2:
            continue
        for i in range(m):
            for j in range(m):
                if i != j:
                    total += 1.0
                    if present[i] == present[j]:
                        agree += 1.0
    return agree / total if total else 0.0


@dataclass
class AlphaResult:
    """A judge-vs-human calibration record (surfaced as ``FitReport.calibration``).

    Codifies the promotion rule in one legible object: a model judge is ``promoted`` to
    unattended use only once its agreement with the human raters reaches the
    :data:`ALPHA_RELIABLE` band.
    """

    alpha: float
    level: str
    n_units: int
    n_raters: int
    percent_agreement: float
    band: str
    promoted: bool


def calibrate_judge_vs_human(
    human_grades, judge_grades, *, level: str = "ordinal"
) -> AlphaResult:
    """Compute judge-vs-human agreement and the promotion verdict (report 08 §2.3).

    Stacks the human rating row(s) and the model-judge row into one reliability matrix
    and returns an :class:`AlphaResult`; ``promoted`` is ``True`` iff α reaches the
    reliable band — the model judge may then be trusted unattended on that slice.

    Args:
        human_grades: A 1-D per-unit human grade sequence, or a 2-D ``(humans × units)``
            matrix (``nan`` = missing).
        judge_grades: The model judge's 1-D per-unit grades (``nan`` = missing).
        level: The measurement level (default ``'ordinal'``).

    Returns:
        An :class:`AlphaResult`.
    """
    import numpy as np

    human = np.asarray(human_grades, dtype=float)
    if human.ndim == 1:
        human = human[None, :]
    judge = np.asarray(judge_grades, dtype=float)[None, :]
    return alpha_result(np.vstack([human, judge]), level=level)


def alpha_result(reliability_data, *, level: str = "ordinal") -> AlphaResult:
    """An :class:`AlphaResult` for any ``(raters × units)`` matrix (``nan`` = missing).

    The one place α, its band and the promotion rule are put together: used for the
    judge-vs-human matrix here and for human-only agreement in :mod:`foley.eval.panel`.
    """
    import numpy as np

    # (a masked cell of a masked array is missing too)
    data = np.ma.filled(np.ma.asarray(reliability_data, dtype=float), np.nan)
    alpha = krippendorff_alpha(data, level=level)
    n_rated = int(np.sum(np.sum(~np.isnan(data), axis=0) >= 2))
    return AlphaResult(
        alpha=alpha,
        level=level,
        n_units=n_rated,
        n_raters=data.shape[0],
        percent_agreement=percent_agreement(data),
        band=reliability_band(alpha),
        promoted=alpha >= ALPHA_RELIABLE,
    )
