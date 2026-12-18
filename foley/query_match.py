"""Does a search hit sound like the query? A visible ``weak match`` mark, never a hidden hit.

A hybrid search always returns its ``k`` best hits, however poor the best is. On a small
local library that is a trap: asked for "cassette tape fast-forward", a library of four
sounds (three door creaks and a laser zap) returned all four, each with a CLAP score at
or under 0.25 and nothing to say none of them was a tape sound, and the caller concluded
no such sound existed. :func:`flag_weak_matches` marks each hit whose text-audio cosine is
under :data:`TAU_CLAP` (``candidate.query_match == 'weak'`` plus a ``weak match`` note),
and warns ``No hit matches ...`` with the next rungs of the ladder when none clears it.
Hits are never dropped or reordered: the mark is information, not a filter.

The score is the CLAP cosine the retrieval already computed (``clap_score``); a hit the
keyword ranker found alone (``clap_score is None``) is scored from its stored vector. Like
:mod:`foley.prompt_match`, a library whose embedder does not say its text and audio
spaces are comparable (no ``prompt_match_threshold``: a test's bag-of-words fake, an
embedder that is not CLAP) gives ``query_match == 'unchecked'`` with the reason: never a
silent pass.

Stdlib-only import; ``numpy`` loads only to score an unscored hit.
"""

from __future__ import annotations

import warnings
from typing import Optional

#: The CLAP cosine under which a search hit is marked a ``weak match``. The same gate the
#: SELECT agent's ``clap`` rung accepts a retrieved clip with
#: (:class:`foley.agent.verify.ClapJudge`). Measured with ``laion/larger_clap_general``
#: on a four-sound library (three door/wood creaks, a laser zap): every top hit for an
#: unrelated query (tape rewind, record scratch, whoosh, explosion, dog bark) scored
#: <= 0.27, while clear matches ("wood creaking", "creaky door") scored 0.31-0.46. The
#: calibrated prompt-match threshold (~0.14, :mod:`foley.prompt_match`) is too low here:
#: it was set against easy cross-prompt negatives near 0, and a retrieval's wrong hits
#: are the library's *nearest* sounds, not random ones. A false ``weak`` costs one
#: listen; a false pass sends the caller away believing the sound does not exist.
TAU_CLAP: float = 0.35

#: ``query_match`` values: the hit clears :data:`TAU_CLAP`, does not, or was not checked.
MATCH, WEAK, UNCHECKED = "match", "weak", "unchecked"

#: What to do when the local library has no match: the rungs after ``foley.search``.
NEXT_RUNGS: str = (
    "Next rungs: foley.add_from('freesound', query=...) (needs $FREESOUND_API_KEY) or "
    "the keyless foley.add_from('openverse', query=...) / "
    "foley.add_from('wikimedia_commons', query=...), then search again; then "
    "foley.generate(prompt, duration_s=...)."
)


def flag_weak_matches(
    hits: list,
    query: str,
    *,
    library=None,
    embedder=None,
    tau_clap: float = TAU_CLAP,
    warn: bool = True,
    stacklevel: int = 2,
) -> list:
    """Mark each hit under ``tau_clap`` as a ``weak match``; return ``hits`` (same list, same order).

    Sets ``candidate.query_match`` to ``'match'`` / ``'weak'`` / ``'unchecked'`` and, for
    ``weak`` and ``unchecked``, appends a one-line note to ``candidate.notes``. Nothing
    is dropped.

    Args:
        hits: The :class:`~foley.base.Candidate` list a text search returned.
        query: The text the hits were searched for.
        library: The library searched: its ``embedder`` decides whether the scores are
            comparable at all, and its ``vindex`` scores a keyword-only hit.
        embedder: Overrides ``library.embedder``.
        tau_clap: The threshold (default :data:`TAU_CLAP`).
        warn: Emit a ``UserWarning`` starting ``No hit matches`` when hits were checked
            and none clears ``tau_clap``.
        stacklevel: Passed to :func:`warnings.warn` (the caller's frame by default).

    >>> from foley.base import Candidate, SoundRecord
    >>> hits = [Candidate(sound=SoundRecord(id="a"), clap_score=0.9)]
    >>> flag_weak_matches(hits, "a door", embedder=None)[0].query_match
    'unchecked'
    """
    if not hits:
        return hits
    emb = embedder if embedder is not None else getattr(library, "embedder", None)
    reason = _uncheckable(emb)
    if reason is not None:
        for c in hits:
            _mark(c, UNCHECKED, f"query match: unchecked ({reason})")
        return hits
    scores = _scores(hits, query, library=library, embedder=emb)
    for c, score in zip(hits, scores):
        if score is None:
            _mark(
                c, UNCHECKED, "query match: unchecked (no CLAP vector for this sound)"
            )
        elif score >= tau_clap:
            _mark(c, MATCH, None)
        else:
            _mark(
                c,
                WEAK,
                f"weak match: CLAP similarity {score:.3f} < {tau_clap:.2f} for "
                f"{query!r}; probably not the sound asked for",
            )
    checked = [s for s in scores if s is not None]
    if warn and checked and all(c.query_match != MATCH for c in hits):
        warnings.warn(
            f"No hit matches {query!r}: the best of {len(hits)} hit(s) scored "
            f"{max(checked):.3f} < {tau_clap:.2f}, so each is marked 'weak match'. "
            "The local library may hold only a handful of sounds; this does not mean "
            f"no such sound exists. {NEXT_RUNGS}",
            UserWarning,
            stacklevel=stacklevel + 1,
        )
    return hits


def _uncheckable(embedder) -> Optional[str]:
    """Why ``embedder``'s scores cannot be read as a match, or ``None`` when they can."""
    if embedder is None:
        return "no embedder"
    try:
        threshold = getattr(embedder, "prompt_match_threshold", None)
    except Exception as exc:  # noqa: BLE001 - a check that cannot run is "unchecked"
        return f"{type(exc).__name__}: {exc}"
    if threshold is None:
        return (
            f"{type(embedder).__name__} does not compare text with audio "
            "(no prompt_match_threshold)"
        )
    return None


def _scores(hits, query, *, library, embedder) -> "list[Optional[float]]":
    """Each hit's text-audio cosine: its ``clap_score``, else scored from its stored vector."""
    scores = [c.clap_score for c in hits]
    missing = [i for i, s in enumerate(scores) if s is None]
    get_vector = getattr(getattr(library, "vindex", None), "get_vector", None)
    if not missing or get_vector is None:
        return scores
    import numpy as np

    try:
        qvec = np.asarray(embedder.embed_text(query), dtype=np.float64).reshape(-1)
    except Exception:  # noqa: BLE001 - unscored hits stay unchecked
        return scores
    for i in missing:
        vec = get_vector(hits[i].sound.id)
        if vec is not None:
            v = np.asarray(vec, dtype=np.float64).reshape(-1)
            denom = float(np.linalg.norm(v) * np.linalg.norm(qvec)) or 1.0
            scores[i] = float(v @ qvec) / denom
    return scores


def _mark(candidate, status: str, note: Optional[str]) -> None:
    """Set ``candidate.query_match`` and add ``note`` once (a re-flag does not repeat it)."""
    candidate.query_match = status
    if note and note not in candidate.notes:
        candidate.notes.append(note)
