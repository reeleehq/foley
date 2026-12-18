"""Canonical data models for foley — the single source of truth (SSOT) types.

This module is stdlib-only and declarative: it defines the dataclasses, enums,
and affordance registries every other layer shares, plus generic dict/JSON
(de)serialization. It contains NO policy (see ``foley.licensing``) and NO I/O
(see ``foley.stores`` / ``foley.audio``).

Serialization contract:
    * ``record.to_dict()``  -> a plain dict (nested dataclasses recursed via
      ``dataclasses.asdict``; enum members preserved, and JSON-safe because every
      enum subclasses ``str``).
    * ``record.to_json()``  -> a JSON string.
    * ``Cls.from_dict(d)`` / ``Cls.from_json(s)`` -> reconstructs, coercing enum
      fields from their string values and nested ``LicenseRecord`` from its dict.
      Unknown keys are ignored (forward-compatible schema evolution); missing keys
      fall back to field defaults.
"""

from __future__ import annotations

import dataclasses
import json
import math
import typing
from dataclasses import dataclass, field
from enum import Enum
from collections.abc import Mapping
from typing import Any, Iterable, Optional, Union

SCHEMA_VERSION: int = 1


# ---------------------------------------------------------------------------
# Enums — closed, cross-layer, persisted vocabularies
# ---------------------------------------------------------------------------
# All enums subclass ``(str, Enum)`` so they (a) give enum ergonomics, (b) compare
# equal to their persisted string value, and (c) serialize to their ``.value``
# string under ``json.dumps`` with no custom encoder. ``from_dict`` coerces the
# string back via ``EnumClass(value)``.


class StorageMode(str, Enum):
    """How a sound's bytes are held (DERIVED from ``license.cache_bytes_ok``)."""

    by_value = "by_value"  # bytes cached in the byte store
    by_reference = "by_reference"  # URI + provenance only; no bytes stored


class AcquisitionMethod(str, Enum):
    """How a sound entered foley (retrieval channel or origin)."""

    api = "api"
    bulk = "bulk"
    scrape_pointer = "scrape_pointer"
    generated = "generated"
    user = "user"


class CandidateOrigin(str, Enum):
    """Whether a candidate was retrieved from the index or freshly generated."""

    retrieved = "retrieved"
    generated = "generated"


class Salience(str, Enum):
    """How prominent a sound event is within a passage."""

    high = "high"
    medium = "medium"
    low = "low"


class Layer(str, Enum):
    """Mix layer (shared by ``SoundEvent`` now and ``TimelineItem`` later)."""

    voice = "voice"
    sfx_fg = "sfx_fg"
    ambience = "ambience"
    stinger = "stinger"
    music = "music"


def checked_layers(layers) -> "Optional[frozenset[Layer]]":
    """``layers`` (names or :class:`Layer` members) as a set of members, checked up
    front so a typo raises before any paid call (reeleehq/foley#316). A single name is
    one layer, not its letters; ``None`` stays ``None`` (every layer).

    >>> checked_layers(["ambience", Layer.sfx_fg]) == {Layer.ambience, Layer.sfx_fg}
    True
    >>> checked_layers("ambience") == {Layer.ambience}
    True
    >>> checked_layers({"ambiance"})
    Traceback (most recent call last):
    ...
    ValueError: 'ambiance' is not a mix layer; the layers are voice, sfx_fg, ambience, stinger, music
    """
    if layers is None:
        return None
    if isinstance(layers, str):
        layers = [layers]
    known = {layer.value for layer in Layer}
    for x in layers:
        if (x.value if isinstance(x, Layer) else x) not in known:
            raise ValueError(
                f"{x!r} is not a mix layer; the layers are "
                + ", ".join(layer.value for layer in Layer)
            )
    return frozenset(Layer(x) for x in layers)


class Anchor(str, Enum):
    """How a WEAVE ``Placement`` binds its symbolic time to the narration (report 06 §2.4).

    ``absolute`` is a fixed offset; the rest resolve against the forced-aligned
    ``word_timeline`` — ``word`` to a trigger word's onset, ``sentence`` across a
    sentence span, ``scene``/``paragraph`` to a boundary's first spoken word.
    """

    absolute = "absolute"
    word = "word"
    sentence = "sentence"
    scene = "scene"
    paragraph = "paragraph"


class MatchKind(str, Enum):
    """HOW a :class:`Placement`'s anchor was resolved against the narration (#263).

    ``exact`` — the cue word was spoken as written; ``stem`` — a word sharing its stem
    (an inflection, or the spoken part of a compound cue); ``fuzzy`` — only a lexically
    similar word (it may be a false match: ``thunder`` lands on "under"); ``fallback`` —
    nothing matched (or there were no word timings), so the stored onset or the whole
    narration was used; ``absolute`` — the placement names no word to match (an
    absolute offset, or a bed with no cue spanning the narration).
    """

    exact = "exact"
    stem = "stem"
    fuzzy = "fuzzy"
    fallback = "fallback"
    absolute = "absolute"


#: The match kinds whose sound may not sit on its cue word, and why — the SSOT the weave
#: notes and the taste eval both flag (#263).
SUSPECT_MATCH_KINDS: "dict[MatchKind, str]" = {
    MatchKind.fuzzy: "only a similar word (it may be the wrong one)",
    MatchKind.fallback: "no spoken word (placed at a fallback onset)",
}


class VerifyLevel(str, Enum):
    """Which rung of the verification ladder produced a ``Verdict``."""

    clap = "clap"
    listen = "listen"
    judge = "judge"


# NOTE: ``QCStatus`` lives in ``foley.qc`` (tightly coupled to ``QCReport``), NOT
# here — ``base.py`` keeps ``SoundRecord.qc`` as a plain ``Optional[dict]`` so it
# never imports ``qc.py`` (avoids a base->qc dependency and keeps ``import
# foley.base`` free of numpy).


# ---------------------------------------------------------------------------
# Affordances + the two registries (mirrors ``arioso.base.AFFORDANCES``)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Affordance:
    """Descriptor for a unified parameter affordance (arioso analog).

    Attributes:
        name: Canonical parameter name used at the façade level.
        type: Expected Python type.
        description: Human-readable description.
        default: Default value (``None`` = no default / required).
        stage: ``'query'`` (search/find/filter) or ``'generate'``.
        carries_meaning: Dropping it would change what the caller gets (a seed they
            will rely on to reproduce, content they asked to exclude), so a backend
            that cannot honour it raises instead of dropping it (#53).
        choices: The values it accepts, when it is an enumeration (``sort``,
            ``kind``); any other value raises ``ValueError`` before any call.
        renamed_from: The name it had before a release renamed it (#75): passing
            the old name raises a ``TypeError`` naming this one (see
            :func:`reject_renamed`). For a generation affordance, the generations
            cache still reads entries kept under the old name.
        bounds: ``(lo, hi)`` for a number (either end ``None``: open), checked
            before any call where the affordance's registry says so (see
            :func:`check_edit_args`).
    """

    name: str
    type: type
    description: str
    default: Any = None
    stage: str = "query"
    carries_meaning: bool = False
    choices: Optional[tuple] = None
    renamed_from: Optional[str] = None
    bounds: Optional[tuple] = None


#: Unified query-stage parameters (search / find / filter surface).
QUERY_AFFORDANCES: dict[str, Affordance] = {
    "query": Affordance("query", str, "Natural-language query", renamed_from="text"),
    "semantic_text": Affordance(
        "semantic_text", str, "Query for CLAP semantic space", stage="query"
    ),
    "k": Affordance("k", int, "Number of results", 10),
    "filters": Affordance("filters", dict, "Metadata predicates (SQL-style)"),
    "ucs_category": Affordance("ucs_category", str, "UCS CatID facet"),
    "audioset_label": Affordance(
        "audioset_label", str, "AudioSet ontology facet (rolls up children)"
    ),
    "duration_range": Affordance("duration_range", tuple, "(min_s, max_s)"),
    "min_snr": Affordance("min_snr", float, "QC filter: min SNR dB"),
    "commercial_ok": Affordance("commercial_ok", bool, "License filter shorthand"),
    "license": Affordance("license", str, "Explicit license id constraint"),
    "similar_to": Affordance(
        "similar_to", str, "Source sound id: more like this one (a source that has it)"
    ),
    "page": Affordance(
        "page", int, "Results page (1-based; k per page)", 1, carries_meaning=True
    ),
    "sort": Affordance(
        "sort",
        str,
        "Result order",
        "relevance",
        choices=("relevance", "newest", "popular", "duration"),
    ),
    "include_explicit": Affordance(
        "include_explicit", bool, "Also return explicit / sensitive results", False
    ),
    "include_pronunciations": Affordance(
        "include_pronunciations",
        bool,
        "Also return recordings of a person saying a word (#295, #319)",
        False,
    ),
    "sources": Affordance(
        "sources",
        list,
        "Restrict an aggregator to these of its providers",
        carries_meaning=True,
    ),
    # Media kind. Not the taxonomy category (ucs_category), which some sources
    # also call "category" (report 14 §5.1).
    "kind": Affordance(
        "kind",
        str,
        "Media kind: sfx | music",
        "sfx",
        carries_meaning=True,
        choices=("sfx", "music"),
    ),
    "rerank": Affordance("rerank", bool, "Apply second-stage rerank", False),
}

#: Unified generation-stage parameters (generate backends map onto these).
GENERATION_AFFORDANCES: dict[str, Affordance] = {
    "prompt": Affordance("prompt", str, "Sound description", stage="generate"),
    "duration_s": Affordance(
        "duration_s",
        float,
        "Seconds; None => backend auto",
        stage="generate",
        renamed_from="duration",
    ),
    "model": Affordance(
        "model",
        str,
        "Pin a model / version (stored as generator_version); None => the backend's",
        stage="generate",
        carries_meaning=True,
    ),
    "prompt_influence": Affordance(
        "prompt_influence",
        float,
        "0..1 unified adherence; None => the backend's native default",
        stage="generate",
    ),
    "negative_prompt": Affordance(
        "negative_prompt",
        str,
        "Content to exclude",
        stage="generate",
        carries_meaning=True,
    ),
    "steps": Affordance("steps", int, "Diffusion/flow steps", stage="generate"),
    "seed": Affordance(
        "seed",
        int,
        "Reproducibility (capture in provenance)",
        stage="generate",
        carries_meaning=True,
    ),
    "loop": Affordance("loop", bool, "Seamless-loopable clip", False, "generate"),
    "output_format": Affordance(
        "output_format", str, "wav|opus|mp3", "wav", "generate"
    ),
    "sample_rate": Affordance(
        "sample_rate",
        int,
        "Requested rate (Hz); the actual rate is measured and recorded",
        stage="generate",
    ),
    "expand_prompt": Affordance(
        "expand_prompt",
        bool,
        "Let the backend rewrite the prompt (the prompt it used is recorded)",
        stage="generate",
    ),
    # Video-to-audio (#74): only a backend whose config declares modes=['v2a'] takes
    # it; any other raises rather than generate sound that ignores the picture.
    "video": Affordance(
        "video",
        object,
        "The picture to sound (a URL, a RemoteVideo, a local path or bytes; keyed "
        "by content)",
        stage="generate",
        carries_meaning=True,
    ),
    "keep_source_audio": Affordance(
        "keep_source_audio",
        bool,
        "Keep the video's own speech and build the sound around it",
        False,
        "generate",
    ),
    # A category preset of the sfxr family (laser, pickup, ...; #76, report 13 §2E):
    # only a procedural source takes it, and its config's ``presets`` is the list it
    # accepts (foley.sources.base.resolve_preset); the synthesis params stay native.
    "preset": Affordance(
        "preset", str, "Category preset (procedural sources)", stage="generate"
    ),
}


#: Edit-stage parameters (#162): an edit is a generation whose input includes a source
#: clip. Only a source whose config declares ``modes=['edit']`` takes them (see
#: :func:`foley.edit`); a text-to-audio or video-to-audio source refuses ``audio=``.
EDIT_AFFORDANCES: dict[str, Affordance] = {
    "audio": Affordance(
        "audio",
        object,
        "The source clip to edit (a URL, a local path or bytes; keyed by content)",
        stage="generate",
        carries_meaning=True,
    ),
    "strength": Affordance(
        "strength",
        float,
        "0..1 how far from the source (1.0 is pure generation); None => the backend's",
        stage="generate",
        carries_meaning=True,
        bounds=(0.0, 1.0),
    ),
    "inpaint_start_s": Affordance(
        "inpaint_start_s",
        float,
        "Start of the window to regenerate (s into the source)",
        stage="generate",
        carries_meaning=True,
        bounds=(0.0, None),
    ),
    "inpaint_end_s": Affordance(
        "inpaint_end_s",
        float,
        "End of the window to regenerate (s into the source)",
        stage="generate",
        carries_meaning=True,
        bounds=(0.0, None),
    ),
    "extend_before_s": Affordance(
        "extend_before_s",
        float,
        "Seconds of new sound before the source",
        stage="generate",
        carries_meaning=True,
        bounds=(0.0, None),
    ),
    "extend_after_s": Affordance(
        "extend_after_s",
        float,
        "Seconds of new sound after the source",
        stage="generate",
        carries_meaning=True,
        bounds=(0.0, None),
    ),
}


@dataclass(frozen=True)
class EditOp:
    """One edit operation and the :data:`EDIT_AFFORDANCES` it takes (a row of :data:`EDIT_OPS`).

    Attributes:
        name: The op name (``foley.edit(source, op)``; a source config's ``edit_op``).
        description: What it does.
        requires: Parameters that must all be given.
        requires_any: Parameters of which at least one must be given and above 0.
        accepts: Optional parameters.
        ordered: ``(lo, hi)`` parameter pairs that must satisfy ``lo < hi``.
        within_clip: Parameters (times into the source) that may not pass its end.
        adds: Parameters whose seconds the output adds to the source's length.
    """

    name: str
    description: str
    requires: tuple = ()
    requires_any: tuple = ()
    accepts: tuple = ()
    ordered: tuple = ()
    within_clip: tuple = ()
    adds: tuple = ()

    @property
    def params(self) -> tuple:
        """Every edit parameter this op takes (the source clip aside)."""
        return (*self.requires, *self.requires_any, *self.accepts)

    def output_seconds(
        self, clip_s: Optional[float], params: Mapping
    ) -> Optional[float]:
        """How long the op's output is for a ``clip_s`` source (``None``: unknown), when
        no ``duration_s`` sets it: the source's length plus what :attr:`adds` adds.

        >>> EDIT_OPS["extend"].output_seconds(4.0, {"extend_after_s": 2.0})
        6.0
        >>> EDIT_OPS["inpaint"].output_seconds(4.0, {"inpaint_start_s": 1.0})
        4.0
        """
        if clip_s is None:
            return None
        return float(clip_s) + sum(float(params.get(p) or 0.0) for p in self.adds)


#: SSOT: the edit operations (report 13 §3: each is offered by two or more providers).
EDIT_OPS: dict[str, EditOp] = {
    op.name: op
    for op in (
        EditOp(
            "audio_to_audio",
            "Regenerate the whole clip from the source (strength: how far from it)",
            accepts=("strength",),
        ),
        EditOp(
            "inpaint",
            "Regenerate one window of the source, keeping the rest",
            requires=("inpaint_start_s", "inpaint_end_s"),
            ordered=(("inpaint_start_s", "inpaint_end_s"),),
            within_clip=("inpaint_start_s", "inpaint_end_s"),
        ),
        EditOp(
            "extend",
            "Add new sound before and/or after the source",
            requires_any=("extend_before_s", "extend_after_s"),
            adds=("extend_before_s", "extend_after_s"),
        ),
    )
}


def check_edit_args(
    op: str,
    affordances: Mapping,
    *,
    clip_s: Optional[float] = None,
    limits: Optional[Mapping] = None,
    floors: Optional[Mapping] = None,
    bounds: Optional[Mapping] = None,
) -> None:
    """Raise ``ValueError`` unless ``affordances`` are a valid call of the edit ``op``.

    Checked before anything is paid for: the op is known, its required parameters are
    given, it is given no other op's parameters, each number is within its
    :attr:`Affordance.bounds` and the backend's own range (``limits``: name -> max;
    ``floors``: name -> min), each ``ordered`` pair is increasing, and a time into the
    source (:attr:`EditOp.within_clip`) does not pass its end (``clip_s``, when known).

    ``bounds`` are the backend's limits on what the parameters make (a config's
    ``edit_limits``, each a ``(lo, hi)`` pair, either ``None``): ``clip_s`` the source
    clip's length, ``span_s`` each ``ordered`` window's length, ``output_s`` the
    output's length (:meth:`EditOp.output_seconds`). A length that cannot be read is
    not checked.

    >>> check_edit_args("inpaint", {"inpaint_start_s": 1.0, "inpaint_end_s": 2.5})
    >>> check_edit_args("inpaint", {"inpaint_start_s": 1.0})
    Traceback (most recent call last):
    ...
    ValueError: the inpaint edit needs inpaint_end_s=
    >>> check_edit_args("extend", {"extend_before_s": 0})
    Traceback (most recent call last):
    ...
    ValueError: the extend edit needs one of extend_before_s=, extend_after_s= above 0
    >>> check_edit_args("inpaint", {"inpaint_start_s": 1, "inpaint_end_s": 9}, clip_s=4)
    Traceback (most recent call last):
    ...
    ValueError: inpaint_end_s=9 is past the end of the 4 s source clip
    >>> check_edit_args("extend", {"extend_after_s": 5}, clip_s=58,
    ...                 bounds={"output_s": (None, 60)})
    Traceback (most recent call last):
    ...
    ValueError: the extend edit's output is 63 s; this backend takes 60 s at most
    """
    spec = EDIT_OPS.get(op)
    if spec is None:
        raise ValueError(f"unknown edit op {op!r}; expected one of {sorted(EDIT_OPS)}")
    given = {
        k: v for k, v in affordances.items() if k in EDIT_AFFORDANCES and v is not None
    }
    given.pop("audio", None)
    foreign = sorted(set(given) - set(spec.params))
    if foreign:
        takes = ", ".join(f"{p}=" for p in spec.params) or "no edit parameters"
        raise ValueError(
            f"the {op} edit does not take {', '.join(f'{p}=' for p in foreign)} "
            f"(it takes {takes})"
        )
    missing = [p for p in spec.requires if p not in given]
    if missing:
        raise ValueError(f"the {op} edit needs {', '.join(f'{p}=' for p in missing)}")
    limits, floors = limits or {}, floors or {}
    for name, value in given.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number, got {value!r}")
        lo, hi = EDIT_AFFORDANCES[name].bounds or (None, None)
        if limits.get(name) is not None:
            hi = limits[name] if hi is None else min(hi, limits[name])
        if floors.get(name) is not None:
            lo = floors[name] if lo is None else max(lo, floors[name])
        if (
            not math.isfinite(value)
            or (lo is not None and value < lo)
            or (hi is not None and value > hi)
        ):
            raise ValueError(f"{name} must be within [{lo}, {hi}], got {value!r}")
    if spec.requires_any and not any(given.get(p, 0) > 0 for p in spec.requires_any):
        names = ", ".join(f"{p}=" for p in spec.requires_any)
        raise ValueError(f"the {op} edit needs one of {names} above 0")
    for lo_name, hi_name in spec.ordered:
        if given[lo_name] >= given[hi_name]:
            raise ValueError(
                f"{lo_name} must be before {hi_name}, got "
                f"{given[lo_name]!r} >= {given[hi_name]!r}"
            )
    if clip_s is not None:
        for name in spec.within_clip:
            if given.get(name, 0) > clip_s:
                raise ValueError(
                    f"{name}={given[name]!r} is past the end of the {clip_s:g} s "
                    "source clip"
                )
    _check_edit_bounds(spec, given, clip_s, bounds or {})


def _check_edit_bounds(
    spec: "EditOp", given: Mapping, clip_s: Optional[float], bounds: Mapping
) -> None:
    """Raise ``ValueError`` for a length outside a backend's ``bounds`` (see
    :func:`check_edit_args`)."""

    def check(what: str, seconds: Optional[float], name: str) -> None:
        lo, hi = bounds.get(name) or (None, None)
        if seconds is None:
            return
        if lo is not None and seconds < lo:
            raise ValueError(
                f"{what} is {seconds:g} s; this backend takes {lo:g} s at least"
            )
        if hi is not None and seconds > hi:
            raise ValueError(
                f"{what} is {seconds:g} s; this backend takes {hi:g} s at most"
            )

    check(f"the {spec.name} edit's source clip", clip_s, "clip_s")
    for lo_name, hi_name in spec.ordered:
        check(
            f"the {lo_name}..{hi_name} window",
            given[hi_name] - given[lo_name],
            "span_s",
        )
    check(
        f"the {spec.name} edit's output", spec.output_seconds(clip_s, given), "output_s"
    )


#: The ``kind`` of the ``transformations`` entry an edit appends to its clip's licence
#: (#162): what it derives from (see :class:`foley.sources.edit.EditLineage`).
EDIT_TRANSFORMATION = "edit"


def reject_renamed(names: Iterable[str], vocabulary: Optional[dict] = None) -> None:
    """Raise ``TypeError`` if any of ``names`` is an affordance's old spelling.

    ``vocabulary`` defaults to :data:`GENERATION_AFFORDANCES`; the old names come
    from each :class:`Affordance`'s ``renamed_from``.

    >>> reject_renamed(["prompt", "duration_s"])
    >>> reject_renamed(["duration"])
    Traceback (most recent call last):
        ...
    TypeError: duration= was renamed duration_s=
    """
    vocabulary = GENERATION_AFFORDANCES if vocabulary is None else vocabulary
    renamed = {a.renamed_from: a.name for a in vocabulary.values() if a.renamed_from}
    for name in names:
        if name in renamed:
            raise TypeError(f"{name}= was renamed {renamed[name]}=")


# ---------------------------------------------------------------------------
# Serialization mixin (generic, stdlib-only)
# ---------------------------------------------------------------------------


def _decode(tp: Any, value: Any) -> Any:
    """Coerce a JSON-decoded value into the field type ``tp``.

    Handles ``Optional``/``Union``, list/set/tuple containers (recursing into
    the element type), ``str``-enums (via ``EnumClass(value)``), and nested
    dataclasses (via their ``from_dict`` when present, else ``**value``).
    Anything else (``dict``, primitives) is returned unchanged.

    Args:
        tp: The declared field type (a resolved type hint).
        value: The raw JSON-decoded value.

    Returns:
        The value coerced to ``tp`` (or unchanged when no coercion applies).

    Raises:
        TypeError: A container field given a string or an object, or a dataclass field
            given anything but an object: JSON that is not this type's (#194).
    """
    if value is None:
        return None
    origin = typing.get_origin(tp)
    if origin is Union:  # Optional[X] / X | None
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        return _decode(args[0], value) if len(args) == 1 else value
    if origin in (list, set, tuple):
        if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Iterable):
            raise TypeError(f"expected a list for {tp}, got {type(value).__name__}")
        args = typing.get_args(tp)
        item_tp = args[0] if args else object
        seq = [_decode(item_tp, v) for v in value]
        return tuple(seq) if origin is tuple else (set(seq) if origin is set else seq)
    if isinstance(tp, type) and issubclass(tp, Enum):
        return tp(value)
    if dataclasses.is_dataclass(tp):
        if not isinstance(value, Mapping):
            raise TypeError(
                f"expected an object for {tp.__name__}, got {type(value).__name__}"
            )
        return tp.from_dict(value) if hasattr(tp, "from_dict") else tp(**value)
    return value


class SerializableMixin:
    """Adds ``to_dict``/``to_json``/``from_dict``/``from_json`` to a dataclass.

    Stdlib-only, DRY, no-magic (de)serialization. Every SSOT dataclass below
    inherits this instead of hand-rolling per-class encoders/decoders.
    """

    def to_dict(self) -> dict:
        """Return the recursive plain-dict form.

        Enum members are preserved (and remain JSON-safe because every enum
        subclasses ``str``); nested dataclasses are recursed via
        ``dataclasses.asdict``.
        """
        return dataclasses.asdict(self)

    def to_json(self, *, indent: Optional[int] = None) -> str:
        """Return a JSON string (str-enums serialize to their ``.value``).

        Args:
            indent: Optional pretty-print indent passed to ``json.dumps``.
        """
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict) -> "SerializableMixin":
        """Reconstruct an instance from a plain dict.

        Enum fields and nested dataclasses are coerced via :func:`_decode`.
        Unknown keys are ignored (forward-compatible); missing keys fall back
        to field defaults.

        Args:
            d: A plain dict (typically from ``to_dict()`` or ``json.loads``).
        """
        hints = typing.get_type_hints(cls)
        known = {f.name for f in dataclasses.fields(cls)}
        kwargs = {
            k: _decode(hints.get(k, object), v) for k, v in d.items() if k in known
        }
        return cls(**kwargs)

    @classmethod
    def from_json(cls, s: str) -> "SerializableMixin":
        """Reconstruct an instance from a JSON string.

        Args:
            s: A JSON string (typically from ``to_json()``).
        """
        return cls.from_dict(json.loads(s))


# ---------------------------------------------------------------------------
# LicenseRecord — rights + provenance SSOT
# ---------------------------------------------------------------------------


@dataclass
class LicenseRecord(SerializableMixin):
    """Per-sound rights + provenance. SSOT for BOTH ``keep()`` and storage mode.

    The derived permission flags default fail-closed here (the bare-record
    baseline) — with one deliberate exception: ``embed_in_derivative_ok``
    defaults ``True`` (the normal case for a licensed sound). That is not a live
    bypass: ``keep()`` checks ``rights_verified`` first, so an unverified record
    is rejected regardless. Populate the flags from the ``license_id`` via
    ``foley.licensing.apply_license_flags`` (source overrides win). Never
    hand-set the derived flags — always route through the policy layer.
    """

    # identity / origin
    source: str  # 'freesound' | 'user' | 'stable_audio' | ...
    source_id: Optional[str] = None
    source_url: Optional[str] = None
    acquisition_method: AcquisitionMethod = AcquisitionMethod.user
    retrieved_at: Optional[str] = None  # ISO-8601
    adapter_version: Optional[str] = None
    content_sha256: Optional[str] = None

    # rights (normalized)
    license_id: str = "unknown"  # SPDX id or RemArc / Sonniss-GDC / ElevenLabs-SFX / Stability-Community / Proprietary-<vendor>
    license_name: Optional[str] = None
    license_version: Optional[str] = None
    license_url: Optional[str] = None
    rights_holder: Optional[str] = None
    creator_name: Optional[str] = None
    creator_url: Optional[str] = None

    # derived flags (SSOT for filtering; fail-closed baseline)
    commercial_ok: bool = False
    embed_in_derivative_ok: bool = True  # normal case
    redistribute_standalone_ok: bool = False  # COPYRIGHT: raw-file re-exposure
    cache_bytes_ok: bool = False  # OPERATIONAL: may foley persist bytes? (Freesound TOS => False even for CC0)
    modification_ok: bool = False
    ai_training_ok: bool = False
    # Narrows ai_training_ok when the rights holder states WHICH AI use is allowed:
    # None (no narrowing) | 'none' | 'open_source_only' | 'nc_open_source_only'.
    # See foley.licensing.ai_use_permitted (#69).
    ai_training_scope: Optional[str] = None
    gen_ai_preference: Optional[str] = None  # the raw value a source served (Freesound)
    revenue_cap_usd: Optional[int] = None  # e.g. 1_000_000 for Stability-Community
    # What the licence rests on, so an aggregator's label is never read as the model's
    # licence (#77): None (not stated) | 'model-licence' | 'vendor-tos' |
    # 'aggregator-label' (foley.licensing.LICENSE_BASES), and how sure foley is that it
    # applies to this route: None | 'confirmed' | 'unverified'.
    license_basis: Optional[str] = None
    license_basis_confidence: Optional[str] = None
    # Whether the vendor that made the clip keeps a licence to reuse it (trains on it,
    # or sublicenses it to other users): None = unknown, never "no". Not a grant.
    vendor_trains_on_output: Optional[bool] = None
    # Whether the rights end with the subscription that granted them (a subscriber
    # library: Epidemic Sound, Artlist): None = unknown, never "no". Not a grant: only
    # a source that states it sets it, and a derivative of a bound sound stays bound.
    subscription_bound: Optional[bool] = None
    # Obligations of the source's API terms that are not a credit line (Freesound API
    # ToS §3), one sentence each; a credit's notice goes in notice_text_required.
    terms_notes: list = field(default_factory=list)

    # attribution
    requires_attribution: bool = False
    attribution_text: Optional[str] = None
    notice_text_required: Optional[str] = None

    # provenance / transformation
    transformations: list = field(
        default_factory=list
    )  # ordered ops; non-empty => "(modified)"
    # The licence ids of every sound this one derives from (an edit's source, and the
    # sources that source derived from, #214). Each one bounds the derived flags:
    # ``apply_license_flags`` ANDs their rows in, so a re-derivation from
    # ``license_id`` (a restamp) can never widen a derivative. Empty: not derived.
    derived_from_license_ids: list = field(default_factory=list)

    # generation (present iff generated: by a model, is_ai_generated, or procedurally)
    is_ai_generated: bool = False
    generator_model: Optional[str] = None
    generator_version: Optional[str] = None
    generation_prompt: Optional[str] = None  # the prompt foley sent
    generation_prompt_used: Optional[str] = None  # the one the backend reports using
    generation_seed: Optional[int] = None
    generation_params: dict = field(default_factory=dict)
    watermark: Optional[dict] = (
        None  # {"present": True, "method": "audioseal", "version": ...}
    )
    # The VENDOR's own watermark statement (#77), never foley's AudioSeal above:
    # {"present": True | False | None, "statement": str | None, "reported_by":
    # "config" | "response"}. None: the source says nothing.
    vendor_watermark: Optional[dict] = None
    c2pa_manifest_ref: Optional[str] = None

    @property
    def generation_reproducible(self) -> Optional[bool]:
        """Whether this generated clip can be made again: ``True`` iff a seed was recorded.

        ``None`` for a sound that was not generated (by a model, or procedurally). A
        backend with no seed (ElevenLabs, Sonilo) records none, so its clips read
        ``False`` rather than carrying a seed that would reproduce nothing (#75). A
        seed is necessary, not sufficient: a hosted endpoint can change its model
        behind the same id. A clip whose ``generation_params`` say ``bit_exact``
        is ``False`` (pyfxr's noise waveform, #76) is ``False``: the same seed and
        params render different bytes. A prompt the backend rewrote
        (``expand_prompt``) is ``False`` too: replaying it runs the rewrite again.
        """
        generated = self.acquisition_method == AcquisitionMethod.generated
        if not (self.is_ai_generated or generated):
            return None
        rewritten = self.generation_prompt_used not in (None, self.generation_prompt)
        bit_exact = (self.generation_params or {}).get("bit_exact", True)
        return self.generation_seed is not None and not rewritten and bit_exact

    # safety / disclosure
    contains_recognizable_voice: bool = False
    potential_trademark: bool = False
    disclosure_recommended: bool = False  # EU AI Act Art.50 hint
    rights_verified: bool = False  # False => unknown => fail-closed
    verified_at: Optional[str] = None
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        # A stored JSON ``null`` (or a caller's ``None``) for a lineage list reads as
        # empty, so no re-derivation or copy of the record trips on ``list(None)``.
        if self.transformations is None:
            self.transformations = []
        if self.derived_from_license_ids is None:
            self.derived_from_license_ids = []
        if self.terms_notes is None:
            self.terms_notes = []


# ---------------------------------------------------------------------------
# SoundRecord — canonical per-sound record
# ---------------------------------------------------------------------------


@dataclass
class SoundRecord(SerializableMixin):
    """Canonical SSOT per sound.

    Audio bytes + CLAP vector live in SEPARATE stores keyed by the same id; this
    record holds a content-hash ``uri``, never raw bytes.
    """

    # identity
    id: str
    content_sha256: Optional[str] = None  # content-address key into `sounds`
    hash_algo: str = "sha256"

    # storage (report 09)
    uri: Optional[str] = None  # content key | local path | s3://… | https://…
    storage_mode: StorageMode = (
        StorageMode.by_reference
    )  # DERIVED from license.cache_bytes_ok
    archive_format: Optional[str] = None  # 'flac'
    source_sample_rate: Optional[int] = None  # preserved native rate (e.g. 96/192 kHz)
    source_bit_depth: Optional[int] = None

    # rights + provenance
    license: LicenseRecord = field(default_factory=lambda: LicenseRecord(source="user"))

    # descriptive text (feeds BM25 + display)
    caption: Optional[str] = None
    tags: list = field(default_factory=list)

    # controlled taxonomy
    ucs_category: Optional[str] = None
    ucs_subcategory: Optional[str] = None
    audioset_labels: list = field(default_factory=list)

    # audio technical facts
    duration_s: Optional[float] = None
    sample_rate: Optional[int] = None  # working/delivered rate
    channels: Optional[int] = None
    loudness_lufs: Optional[float] = None
    format: Optional[str] = None  # 'wav'|'flac'|'opus'|'mp3'

    # quality control (report 08; QCReport.to_dict())
    qc: Optional[dict] = None

    # retrieval index refs (NOT inlined in list views)
    embedding_model: Optional[str] = None
    embedding_dim: Optional[int] = None
    embedding_ref: Optional[str] = None

    # cross-work continuity
    named_cue: Optional[str] = None

    schema_version: int = SCHEMA_VERSION


# ---------------------------------------------------------------------------
# SELECT-stage models — SoundEvent, Verdict, Candidate
# ---------------------------------------------------------------------------


@dataclass
class SoundEvent(SerializableMixin):
    """One salient, physically-audible event decomposed from a passage."""

    query: str
    layer: Layer = Layer.sfx_fg
    diegetic: bool = True
    salience: Salience = Salience.medium
    onset: Optional[str] = None  # symbolic anchor, resolved by WEAVE
    loop: bool = False
    ucs_catid: Optional[str] = None
    audioset: list = field(default_factory=list)
    era_place: Optional[str] = None  # anachronism guard


@dataclass
class Verdict(SerializableMixin):
    """The result of one verification rung for a candidate."""

    match: bool
    confidence: float  # 0..1
    reason: str = ""
    level: VerifyLevel = VerifyLevel.clap


@dataclass
class Candidate(SerializableMixin):
    """A ranked, license-checked, (optionally) verified sound for one SoundEvent.

    Retrieval and generation return the SAME shape; only ``origin`` differs.
    Nested ``sound`` / ``event`` / ``verdict`` dataclasses are decoded generically
    by :func:`_decode` — no per-field code needed.
    """

    sound: SoundRecord
    origin: CandidateOrigin = CandidateOrigin.retrieved
    event: Optional[SoundEvent] = None
    clap_score: Optional[float] = None
    bm25_score: Optional[float] = None
    rrf_score: Optional[float] = None
    rerank_score: Optional[float] = None
    verdict: Optional[Verdict] = None
    license_ok: Optional[bool] = None  # result of keep()
    # does a search hit sound like its query (foley.query_match): 'match' | 'weak' |
    # 'unchecked'; None when nothing asked (a hit from SoundLibrary.search directly)
    query_match: Optional[str] = None
    preview_uri: Optional[str] = None
    # honesty about the call that produced it (#53, #57): every dropped / clamped /
    # substituted parameter, and the estimated vs actual cost (None = unknown)
    notes: list = field(default_factory=list)
    cost_estimate_usd: Optional[float] = None
    cost_actual_usd: Optional[float] = None

    #: The clip's bytes when foley holds them nowhere it can serve them from — a
    #: ``generate(store=False)`` preview (the archive bytes the library would have
    #: stored). A plain class attribute, NOT a dataclass field, so it is never
    #: serialized: ``to_dict``/``to_json`` stay byte-free (cf. ``IngestReport.exception``).
    #: ``copy``/``deepcopy``/``pickle`` keep it; ``dataclasses.replace`` and a
    #: ``from_dict`` round trip drop it.
    audio_bytes = None

    #: The provider's own payload for this candidate (#61): the item JSON a retrieve
    #: source parsed it from (Freesound), or what a generator returned besides the
    #: audio (see :attr:`foley.sources.base.GeneratedClip.raw`), else ``None``. Like
    #: ``audio_bytes``, a plain class attribute, NOT a dataclass field: it is never
    #: serialized, so it never reaches the meta store however large it is.
    raw = None


# ---------------------------------------------------------------------------
# IntendedUse — the caller's rights intent
# ---------------------------------------------------------------------------


#: The ISO 3166-1 alpha-2 country codes (the 249 officially assigned).
ISO_COUNTRY_CODES: frozenset = frozenset(
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN B"
    "O BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE"
    " DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW"
    .split()
)  # fmt: skip
#: Spellings that name a country by another code: the UK's common one and the EU's
#: code for Greece.
TERRITORY_ALIASES = {"UK": "GB", "EL": "GR"}
#: The territory of a sound used everywhere (online publishing reaches every country):
#: a licence that excludes any territory refuses it (#175).
WORLDWIDE = "WORLD"


def normalize_territory(territory: Optional[str]) -> Optional[str]:
    """``territory`` as an ISO 3166-1 alpha-2 code (or :data:`WORLDWIDE`), ``None`` when unstated.

    >>> normalize_territory(" uk "), normalize_territory("EL"), normalize_territory("")
    ('GB', 'GR', None)
    >>> normalize_territory("world")
    'WORLD'

    Raises:
        ValueError: If it is not a country code (a name, an alpha-3 code, a region):
            a licence gate cannot judge what it cannot read.
    """
    if territory is None or not str(territory).strip():
        return None
    code = str(territory).strip().upper()
    code = TERRITORY_ALIASES.get(code, code)
    if code != WORLDWIDE and code not in ISO_COUNTRY_CODES:
        raise ValueError(
            f"territory must be an ISO 3166-1 alpha-2 country code (e.g. 'US', 'FR') "
            f"or {WORLDWIDE!r} (used everywhere), got {territory!r}"
        )
    return code


@dataclass
class IntendedUse(SerializableMixin):
    """What the caller intends to do with a sound; consumed by ``keep()``."""

    commercial: bool = True
    publish: bool = True
    redistribute_standalone: bool = False
    will_train: bool = False
    can_attribute: bool = True
    revenue_usd: int = 0
    allow_voice_or_trademark: bool = False
    #: Where the sound is used (ISO 3166-1 alpha-2, e.g. ``"US"``; ``"UK"`` reads as
    #: ``"GB"``), or ``"WORLD"`` (:data:`WORLDWIDE`: online publishing reaches every
    #: country). Only a licence that excludes territories asks
    #: (``foley.licensing.LICENSE_EXCLUDED_TERRITORIES``); for one, ``None`` fails
    #: closed, and so does ``"WORLD"``.
    territory: Optional[str] = None

    def __post_init__(self):
        self.territory = normalize_territory(self.territory)  # a typo raises here


# ---------------------------------------------------------------------------
# WEAVE render model — the editable, re-renderable sound-design timeline (report 06 §6)
# ---------------------------------------------------------------------------
# The SELECT agent (#7) emits the SPARSE seed — ``TimelineItem`` with only
# ``onset·gain·layer·loop`` and ``SoundDesignTimeline`` with just ``items`` — via
# ``foley.agent.plan()``. The WEAVE stage (#8) GROWS this model *in place*,
# additively: the sparse flat fields stay untouched (so ``plan()`` /
# ``place_in_timeline`` keep working), and the resolved render model layers on top
# through ``Placement`` / ``Processing`` (per item) and ``word_timeline`` / ``master``
# (per timeline). ``TimelineItem.onset`` (a SYMBOLIC str — SELECT's input) and
# ``Placement.onset`` (a RESOLVED float — WEAVE's output) deliberately coexist;
# ``foley.weave.anchor.parse_symbolic_anchor`` is the single bridge between them.


@dataclass
class Placement(SerializableMixin):
    """WHERE/WHEN a clip sits — a symbolic anchor plus its resolved time (report 06 §6.3).

    Filled by WEAVE's aligner+anchor pass. ``onset`` is the resolved start in
    seconds (distinct from the sparse :attr:`TimelineItem.onset` symbolic string);
    ``pre_roll`` shifts the clip earlier so its salient transient — not its file
    start — lands on the anchor (report 06 §2.4). ``match_kind`` records how the
    anchor resolved (:class:`MatchKind`), so a fuzzy or fallback placement is visible.
    """

    anchor: Anchor = Anchor.absolute
    ref: Optional[str] = (
        None  # transcript word / sentence / scene id the anchor binds to
    )
    onset: float = 0.0  # RESOLVED start (seconds), filled by the aligner+anchor pass
    pre_roll: float = 0.0  # lead so the clip's transient lands on the anchor
    duration: Optional[float] = None  # None = full clip length
    loop: bool = False  # seamless-loop to fill ``duration`` (beds)
    match_kind: Optional[MatchKind] = (
        None  # how ``onset`` was resolved; None = unresolved
    )


@dataclass
class Processing(SerializableMixin):
    """HOW a clip sounds — all optional with identity defaults (report 06 §3, §6.3).

    Every field is a no-op at its default, so a sparse item (no ``processing``)
    renders untouched; the mixer departs from dry/centered/full-level only when a
    field is set.
    """

    gain_db: float = 0.0  # relative to the voice bus
    pan: float = 0.0  # -1 (L) .. +1 (R), constant-power
    distance: float = 0.0  # 0 near .. 1 far -> gain + LPF + reverb recipe
    reverb_send: float = 0.0  # 0 dry .. 1 wet (scene bus)
    fade_in: float = 0.008  # s, declick
    fade_out: float = 0.012  # s, declick
    duck_bed: bool = False  # does this item duck the ambience bus?


@dataclass
class TimelineItem(SerializableMixin):
    """One placed sound on the sound-design timeline — sparse seed + resolved render fields.

    SELECT (#7) sets only the sparse flat fields (``clip_ref·onset·gain·layer·loop``);
    WEAVE (#8) additively fills ``id`` / ``placement`` / ``processing`` (and may carry
    the originating ``event`` for provenance). ``enabled`` is a non-destructive mute.
    The sparse flat fields are never removed — they stay SELECT's SSOT input; the render
    reads the resolved ``placement``/``processing`` (falling back to the flat fields when
    those are absent).
    """

    clip_ref: str  # SoundRecord id in the dol library (by reference, never bytes)
    onset: Optional[str] = (
        None  # SYMBOLIC anchor ("on 'pushed open'"); WEAVE resolves it into ``placement``
    )
    gain: float = 0.0  # dB relative to the voice bus (SELECT's sparse level)
    layer: Layer = Layer.sfx_fg
    loop: bool = False
    # --- WEAVE-resolved (all default to None/identity, so a sparse item is valid) ---
    id: Optional[str] = None  # stable cue id (WEAVE fills it via a content hash)
    placement: Optional[Placement] = None  # resolved WHERE/WHEN
    processing: Optional[Processing] = None  # resolved HOW-it-sounds
    event: Optional[dict] = None  # provenance: the originating SoundEvent
    enabled: bool = True  # non-destructive mute


@dataclass
class MasterProfile(SerializableMixin):
    """Loudness master target — the delivery spec as data, not code (report 06 §5.2)."""

    target_lufs: float = -16.0  # podcast default (the dominant spoken-word norm)
    true_peak_db: float = -1.0
    lra: float = 11.0
    #: How far (dB) the master's loudness stage lets the *sample* peak run over
    #: ``true_peak_db`` for the default lookahead limiter to take back (it may take
    #: off a little more, the inter-sample overshoot of those peaks). 0 restores a
    #: static, whole-program master. Transient foley (a door slam under narration)
    #: needs a few dB to reach the target at all (foley#91).
    max_limiting_db: float = 6.0


#: The named delivery targets (report 06 §5.2). :func:`resolve_master` maps a
#: profile name to one of these; these values are the SSOT so no LUFS literal
#: hides in code.
MASTER_PROFILES: "dict[str, MasterProfile]" = {
    "podcast": MasterProfile(target_lufs=-16.0, true_peak_db=-1.0, lra=11.0),
    "streaming": MasterProfile(target_lufs=-14.0, true_peak_db=-1.0, lra=11.0),
    "broadcast_ebu": MasterProfile(target_lufs=-23.0, true_peak_db=-1.0, lra=7.0),
    "broadcast_atsc": MasterProfile(target_lufs=-24.0, true_peak_db=-2.0, lra=7.0),
}


def resolve_master(master: "Union[str, MasterProfile, None]") -> MasterProfile:
    """Resolve a master spec (profile name, explicit profile, or ``None``) to a ``MasterProfile``.

    Args:
        master: A :data:`MASTER_PROFILES` key (e.g. ``'podcast'``), an explicit
            :class:`MasterProfile`, or ``None`` (-> the podcast default).

    Returns:
        The resolved :class:`MasterProfile`.

    Raises:
        ValueError: If ``master`` is an unknown profile name.
    """
    if master is None:
        return MasterProfile()
    if isinstance(master, MasterProfile):
        return master
    try:
        # Return a fresh copy, never the shared global: MasterProfile is a mutable public
        # dataclass and a timeline is deliberately editable, so aliasing the global would
        # let an in-place edit corrupt the default target for every later resolve().
        return dataclasses.replace(MASTER_PROFILES[master])
    except KeyError:
        raise ValueError(
            f"unknown master profile {master!r}; known: {sorted(MASTER_PROFILES)}"
        ) from None


@dataclass
class SoundDesignTimeline(SerializableMixin):
    """The editable, re-renderable sound-design plan — the SELECT→WEAVE bridge and render SSOT.

    SELECT (#7) emits the SPARSE form (just ``items`` + the run/transcript joins) via
    ``foley.agent.plan()``. WEAVE (#8) grows it additively: ``narration_ref`` binds the
    voice audio, ``word_timeline`` caches the forced alignment (the reproducible seed),
    ``master`` carries the loudness target, and each item gains its resolved
    ``Placement``/``Processing``. ``render(timeline, library)`` is then a PURE function of
    this data + the library, so editing any field and re-rendering reproduces exactly that
    change. ``run_manifest_ref`` == :attr:`foley.obs.RunManifest.run_id` (the reserved #8
    ``plan_ref`` join).
    """

    items: "list[TimelineItem]" = field(default_factory=list)  # rehydrated element-wise
    run_manifest_ref: Optional[str] = None  # join to the obs RunManifest.run_id
    transcript_ref: Optional[str] = None  # narration transcript ref (resolved by WEAVE)
    schema_version: int = SCHEMA_VERSION
    # --- WEAVE-resolved (all defaulted, so the sparse SELECT form stays valid) ---
    narration_ref: Optional[str] = None  # the voice audio (dol ref); WEAVE binds it
    word_timeline: list = field(
        default_factory=list
    )  # [{'word','start','end'}, ...] from forced alignment (the reproducible seed)
    master: MasterProfile = field(default_factory=MasterProfile)  # loudness target
    #: The sound-design bus's level against the narration, in dB, before mastering
    #: (#292): part of the seed, so a re-render from this timeline keeps it. Left out
    #: of :meth:`to_dict` at its 0 dB default, so a timeline that never set it
    #: serialises exactly as before.
    sfx_gain_db: float = 0.0

    def to_dict(self) -> dict:
        """The plain-dict form; ``sfx_gain_db`` only when it is not 0 dB."""
        d = super().to_dict()
        if d.get("sfx_gain_db") == 0.0:
            del d["sfx_gain_db"]
        return d
