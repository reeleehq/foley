"""``foley.search`` marks weak matches and says when nothing matches (``foley.query_match``).

A library of four sounds asked for a sound it does not hold returns its four nearest
anyway; each must carry a visible ``weak match`` mark, and the search must warn ``No hit
matches`` with the next rungs. A matching query is unmarked. A library whose embedder
cannot compare text with audio marks hits ``unchecked``, never a silent pass.
Hermetic: the bag-of-words :class:`~tests.conftest.FakeEmbedder`, no CLAP.
"""

import warnings

import pytest

np = pytest.importorskip("numpy")

import foley  # noqa: E402
from foley.base import LicenseRecord, SoundRecord  # noqa: E402
from foley.index import MemoryIndex, SoundLibrary  # noqa: E402
from foley.query_match import TAU_CLAP, flag_weak_matches  # noqa: E402

from .conftest import FakeEmbedder  # noqa: E402


class ClapLikeEmbedder(FakeEmbedder):
    """The fake, declaring (as CLAP does) that its text and audio spaces are comparable."""

    prompt_match_threshold = 0.2


SOUNDS = {
    "door1": "heavy wooden door creaking open",
    "door2": "a single wooden door creak",
    "wood": "wood creaking",
    "zap": "a laser zap",
}


def _library(embedder):
    lib = SoundLibrary(
        sounds={}, meta={}, vindex=MemoryIndex(dim=64), kindex=None, embedder=embedder
    )
    lib.kindex = lib.vindex
    for sid, caption in SOUNDS.items():
        lic = LicenseRecord(source="test", license_id="CC0-1.0", commercial_ok=True)
        rec = SoundRecord(id=sid, caption=caption, uri=f"test://{sid}", license=lic)
        lib.add(rec, vector=embedder.embed_text(caption)[0])
    return lib


def _search(lib, query, **kw):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        hits = foley.search(query, k=4, commercial_ok=False, library=lib, **kw)
    return hits, [str(w.message) for w in caught if "No hit matches" in str(w.message)]


def test_an_unrelated_query_marks_every_hit_weak_and_warns_with_the_next_rungs():
    hits, warned = _search(_library(ClapLikeEmbedder()), "cassette tape fast-forward")
    assert hits, "hits are never hidden"
    assert all(c.query_match == "weak" for c in hits)
    assert all(any("weak match" in n for n in c.notes) for c in hits)
    assert "weak" in repr(hits[0])
    assert len(warned) == 1
    msg = warned[0]
    assert msg.startswith("No hit matches 'cassette tape fast-forward'")
    for rung in ("freesound", "openverse", "wikimedia_commons", "foley.generate"):
        assert rung in msg


def test_a_matching_query_is_unmarked_and_does_not_warn():
    hits, warned = _search(_library(ClapLikeEmbedder()), "wooden door creaking")
    assert hits[0].sound.id == "door1"
    assert hits[0].query_match == "match"
    assert not any("weak match" in n for n in hits[0].notes)
    assert warned == []


def test_weak_hits_are_marked_never_dropped_or_reordered():
    lib = _library(ClapLikeEmbedder())
    plain = lib.search("wooden door creaking", k=4)
    hits, _ = _search(lib, "wooden door creaking")
    assert [c.sound.id for c in hits] == [c.sound.id for c in plain]
    assert {c.query_match for c in hits} == {"match", "weak"}  # the zap is weak


def test_tau_clap_is_keyword_overridable():
    hits, warned = _search(_library(ClapLikeEmbedder()), "wooden door creaking", tau_clap=1.01)
    assert all(c.query_match == "weak" for c in hits) and len(warned) == 1


def test_an_embedder_that_cannot_compare_text_with_audio_gives_unchecked_not_a_pass():
    hits, warned = _search(_library(FakeEmbedder()), "cassette tape fast-forward")
    assert hits and all(c.query_match == "unchecked" for c in hits)
    assert all(any("unchecked" in n for n in c.notes) for c in hits)
    assert warned == []  # unchecked is not "no match": nothing was measured


def test_a_keyword_only_hit_is_scored_from_its_stored_vector():
    lib = _library(ClapLikeEmbedder())
    hit = lib.search("laser zap", k=1)[0]
    hit.clap_score = None  # as a hit the keyword ranker found alone
    flag_weak_matches([hit], "laser zap", library=lib)
    assert hit.query_match == "match"


def test_the_default_threshold_is_the_clap_rungs_gate():
    from foley.agent.verify import ClapJudge
    import inspect

    default = inspect.signature(ClapJudge.judge).parameters["tau_clap"].default
    assert default == TAU_CLAP == foley.TAU_CLAP
