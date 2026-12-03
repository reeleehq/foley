"""Bulk training-dataset synthesis over foley's generators (#321).

``foley.generate`` makes one sound at a time and files it in a retrieval library. A
training set wants the opposite: many clips from a grid of prompts, seeds and durations,
written to a plain directory with the audit trail a dataset needs, under a hard budget,
and re-runnable without paying twice::

    import foley.dataset as ds

    spec = ds.DatasetSpec(
        prompts={"laser": ["laser zap", "laser blast"], "coin": ["coin pickup"]},
        seeds=range(5),
        backends=("pyfxr",),            # offline and free; a paid backend needs budget_usd
        budget_usd=0.0,
        per_class_seconds={"laser": 600},
    )
    report = ds.synthesize(spec, "~/datasets/sfx-v1")

``out_dir`` then holds::

    audio/<class>/<request_id>.flac   one file per kept clip
    manifest.jsonl                    one row per clip: request, QC, cost and the full LicenseRecord
    terms/<backend>-<hash>.json       the backend's stated terms, as read when the run began
    ATTRIBUTION.md                    credits for the clips whose licences require them
    DATASHEET.md, report.json         what is in it, per-class seconds and synthetic share

Guarantees:

* **Fail-closed rights.** Every clip is checked with the licence gate against
  ``spec.intended_use`` (default: training use). A clip whose licence cannot serve it is
  recorded as ``refused`` with the reason and its audio is not written.
* **Hard budget.** The run is inside a :class:`foley.agent.policy.Budget` of
  ``budget_usd``; the first call the budget refuses ends the run (``stopped='budget'``),
  never a warning. A cost that is unknown counts as a refusal unless the budget approves it.
* **Resumable, idempotent.** A clip's ``request_id`` is the hash of everything that
  determines it (class, prompt, backend, seed, duration, params). A second run skips every
  id already in the manifest whose file exists, so an interrupted run continues and
  paid clips are never bought twice.
* **No retrieval indexing.** Clips are made with ``store=False``.

The generation call is the ``generate_fn`` seam (default :func:`foley.generate`), so tests
and callers with another generator can inject theirs. Everything else here is stdlib.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional, Sequence

__all__ = ["ClipRequest", "DatasetSpec", "DatasetReport", "synthesize", "request_id"]

MANIFEST = "manifest.jsonl"
ERRORS = "errors.jsonl"
DFLT_BUDGET_USD = 1.0


def request_id(**request: Any) -> str:
    """Content address of a clip request: the same request gives the same id.

    >>> a = request_id(klass="laser", prompt="zap", backend="pyfxr", seed=1, duration_s=None)
    >>> a == request_id(duration_s=None, seed=1, backend="pyfxr", prompt="zap", klass="laser")
    True
    >>> a == request_id(klass="laser", prompt="zap", backend="pyfxr", seed=2, duration_s=None)
    False
    """
    blob = json.dumps(request, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


@dataclass(frozen=True)
class ClipRequest:
    """One clip to make: a class label, a prompt, a backend, a seed and a duration."""

    klass: str
    prompt: str
    backend: str
    seed: Optional[int] = None
    duration_s: Optional[float] = None
    params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return request_id(
            klass=self.klass, prompt=self.prompt, backend=self.backend, seed=self.seed,
            duration_s=self.duration_s, params=dict(self.params),
        )  # fmt: skip


@dataclass
class DatasetSpec:
    """What to synthesize: a grid of ``prompts`` (by class) x ``seeds`` x ``durations_s`` x ``backends``.

    Args:
        prompts: ``{class: [prompt, ...]}``; the class is the label of the clips.
        seeds: One clip per seed (a backend that takes no seed ignores it, with a note).
        durations_s: Requested durations; ``None`` leaves the duration to the backend.
        backends: Registered generate sources. Each is a grid axis, so every backend makes
            its own clip of each (prompt, seed, duration); none is a fallback for another.
        budget_usd: Hard cap on the run's spend (default :data:`DFLT_BUDGET_USD`).
        per_class_seconds: Stop making clips of a class once it holds this many seconds
            (counting clips from earlier runs). With ``workers > 1`` a class can overshoot
            by up to ``workers - 1`` clips.
        real_seconds: Seconds of real (non-synthetic) audio per class, only to report each
            class's synthetic share.
        intended_use: The :class:`foley.IntendedUse` every clip must satisfy; ``None``
            means training use (``will_train=True``), so a generator whose licence
            forbids training is refused clip by clip.
        params: Extra provider params, passed to every call (``provider_params``).
        extra: Any further :class:`ClipRequest` to add to the grid.
    """

    prompts: Mapping[str, Sequence[str]]
    seeds: Sequence[Optional[int]] = (0,)
    durations_s: Sequence[Optional[float]] = (None,)
    backends: Sequence[str] = ("pyfxr",)
    budget_usd: float = DFLT_BUDGET_USD
    per_class_seconds: Mapping[str, float] = field(default_factory=dict)
    real_seconds: Mapping[str, float] = field(default_factory=dict)
    intended_use: Any = None
    params: Mapping[str, Any] = field(default_factory=dict)
    extra: Sequence[ClipRequest] = ()

    def requests(self) -> Iterator[ClipRequest]:
        """The grid, class by class (so a per-class target stops one class, not the run)."""
        for klass, prompts in self.prompts.items():
            for prompt, backend, seed, duration in product(
                prompts, self.backends, tuple(self.seeds), tuple(self.durations_s)
            ):
                yield ClipRequest(
                    klass, prompt, backend, seed, duration, dict(self.params)
                )
        yield from self.extra


@dataclass
class DatasetReport:
    """What a run did. ``stopped`` is ``None`` for a finished run, else why it stopped."""

    out_dir: Path
    made: int = 0
    skipped_done: int = 0
    refused: int = 0
    failed: int = 0
    spent_usd: float = 0.0
    stopped: Optional[str] = None
    seconds_by_class: dict = field(default_factory=dict)
    synthetic_share: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {**self.__dict__, "out_dir": str(self.out_dir)}


def synthesize(
    spec: DatasetSpec,
    out_dir,
    *,
    generate_fn: Optional[Callable[..., Any]] = None,
    workers: int = 1,
    generate_kwargs: Optional[Mapping[str, Any]] = None,
) -> DatasetReport:
    """Write the dataset ``spec`` describes into ``out_dir``; return a :class:`DatasetReport`.

    Args:
        spec: The :class:`DatasetSpec`.
        out_dir: The dataset directory (created; an existing one is resumed).
        generate_fn: ``generate_fn(prompt, *, backend, store=False, seed=..., ...)`` returning
            a :class:`foley.Candidate` with ``audio_bytes``; default :func:`foley.generate`.
        workers: Clips made at once (default 1).
        generate_kwargs: Extra keyword arguments for every ``generate_fn`` call, e.g.
            ``{'check_prompt': False}`` to skip the CLAP prompt match (which needs the
            ``foley[clap]`` model) or ``{'level': 'sfx_fg'}``.
    """
    from .agent.policy import Budget
    from .cost import BudgetExceeded, spend_scope

    if generate_fn is None:
        import foley

        generate_fn = foley.generate
    out = Path(os.path.expanduser(str(out_dir)))
    (out / "audio").mkdir(parents=True, exist_ok=True)
    use = spec.intended_use or _training_use()
    state = _State(out, _read_manifest(out), spec.per_class_seconds)
    report = DatasetReport(out)
    _snapshot_terms(out, spec.backends)

    def one(req: ClipRequest) -> None:
        if state.stopped:
            return
        if state.is_done(req):
            report.skipped_done += 1
            return
        if state.class_full(req.klass):
            return
        try:
            row = _make_clip(
                req, generate_fn, use, out, spec.params, generate_kwargs or {}
            )
        except BudgetExceeded as err:
            state.stop("budget", err)
            return
        except (
            Exception
        ) as err:  # one bad clip never loses the run; it is retried next time
            state.log_error(req, err)
            report.failed += 1
            return
        state.add(row)
        report.made += row["status"] == "ok"
        report.refused += row["status"] == "refused"

    budget = Budget(max_usd=spec.budget_usd)
    with spend_scope(budget):
        if workers <= 1:
            for req in spec.requests():
                one(req)
        else:
            with ThreadPoolExecutor(workers) as pool:
                list(pool.map(one, spec.requests()))
    report.stopped = state.stopped
    report.spent_usd = budget.spent_usd
    report.seconds_by_class = state.seconds_by_class()
    report.synthetic_share = _synthetic_share(
        report.seconds_by_class, spec.real_seconds
    )
    _write_documents(out, spec, report)
    return report


# ---------------------------------------------------------------------------
# internals
# ---------------------------------------------------------------------------


def _training_use():
    from .base import IntendedUse

    return IntendedUse(will_train=True)


class _State:
    """The manifest, the per-class tally and the stop flag, behind one lock."""

    def __init__(self, out: Path, done: dict, targets: Mapping[str, float]):
        self.out, self.rows, self.targets = out, dict(done), dict(targets)
        self.stopped: Optional[str] = None
        self._lock = threading.Lock()

    def is_done(self, req: ClipRequest) -> bool:
        row = self.rows.get(req.id)
        return bool(row) and (
            row["status"] == "refused" or (self.out / row["file"]).exists()
        )

    def class_full(self, klass: str) -> bool:
        target = self.targets.get(klass)
        with self._lock:
            return (
                target is not None and self.seconds_by_class().get(klass, 0.0) >= target
            )

    def seconds_by_class(self) -> dict:
        totals: dict = {}
        for row in list(self.rows.values()):
            if row["status"] == "ok":
                totals[row["class"]] = totals.get(row["class"], 0.0) + (
                    row.get("duration_s") or 0.0
                )
        return totals

    def add(self, row: dict) -> None:
        with self._lock:
            self.rows[row["request_id"]] = row
            self._append(MANIFEST, row)

    def stop(self, why: str, err: Exception) -> None:
        with self._lock:
            self.stopped = self.stopped or why
            self._append(ERRORS, {"stopped": why, "error": str(err)})

    def log_error(self, req: ClipRequest, err: Exception) -> None:
        with self._lock:
            self._append(
                ERRORS,
                {
                    "request_id": req.id,
                    "prompt": req.prompt,
                    "error": f"{type(err).__name__}: {err}",
                },
            )

    def _append(self, name: str, obj: dict) -> None:
        with open(self.out / name, "a") as f:
            f.write(json.dumps(obj, sort_keys=True) + "\n")


def _read_manifest(out: Path) -> dict:
    path = out / MANIFEST
    if not path.exists():
        return {}
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return {r["request_id"]: r for r in rows}


def _make_clip(
    req: ClipRequest, generate_fn, use, out: Path, params: Mapping, extra: Mapping
) -> dict:
    from .licensing import checked_refusal_reason

    kwargs: dict = {**extra, "backend": req.backend, "store": False}
    if req.seed is not None:
        kwargs["seed"] = req.seed
    if req.duration_s is not None:
        kwargs["duration_s"] = req.duration_s
    if params:
        kwargs["provider_params"] = dict(params)
    cand = generate_fn(req.prompt, **kwargs)
    lic = cand.sound.license
    qc = getattr(cand.sound, "qc", None) or {}
    cost = (
        cand.cost_actual_usd
        if cand.cost_actual_usd is not None
        else cand.cost_estimate_usd
    )
    row = {
        "request_id": req.id, "class": req.klass, "prompt": req.prompt, "backend": req.backend,
        "seed": req.seed, "duration_s": qc.get("duration_s") or req.duration_s,
        "qc_status": qc.get("status"), "cost_usd": cost,
        "sound_id": cand.sound.id, "license": lic.to_dict(),
        "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }  # fmt: skip
    reason = checked_refusal_reason(lic, use)
    if reason is not None or not cand.audio_bytes:
        return {
            **row,
            "status": "refused",
            "reason": reason or "no audio bytes",
            "file": None,
        }
    rel = f"audio/{_safe(req.klass)}/{req.id}.flac"
    path = out / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(cand.audio_bytes)
    os.replace(tmp, path)  # a file either is whole or is not there
    return {**row, "status": "ok", "file": rel}


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name) or "_"


def _source_config(name: str) -> dict:
    from .sources import registry

    registry.discover_sources()
    entry = registry._SOURCE_REGISTRY.get(name)
    return dict(entry["config"]) if entry else {}


def _snapshot_terms(out: Path, backends: Sequence[str]) -> None:
    """Write what each backend states about its terms, named by content so a change is a new file."""
    from .sources.base import source_stated_terms

    (out / "terms").mkdir(exist_ok=True)
    for name in dict.fromkeys(backends):
        config = _source_config(name)
        body = {
            "backend": name,
            "stated_terms": source_stated_terms(config) if config else None,
            "license": config.get("license"),
            "pricing": config.get("pricing"),
            "data_egress": config.get("data_egress"),
        }
        digest = hashlib.sha256(
            json.dumps(body, sort_keys=True, default=str).encode()
        ).hexdigest()[:8]
        path = out / "terms" / f"{_safe(name)}-{digest}.json"
        if not path.exists():
            stamped = {
                **body,
                "snapshot_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            path.write_text(json.dumps(stamped, sort_keys=True, indent=2, default=str))


def _synthetic_share(seconds: Mapping[str, float], real: Mapping[str, float]) -> dict:
    """Per class: synthetic seconds / (synthetic + real); ``1.0`` where no real audio is declared."""
    return {
        k: round(s / (s + real.get(k, 0.0)), 4) if s + real.get(k, 0.0) else None
        for k, s in seconds.items()
    }


def _write_documents(out: Path, spec: DatasetSpec, report: DatasetReport) -> None:
    rows = list(_read_manifest(out).values())
    ok = [r for r in rows if r["status"] == "ok"]
    credits = sorted({
        r["license"].get("attribution_text") or f"{r['license'].get('creator_name')} ({r['license'].get('license_id')})"
        for r in ok if r["license"].get("requires_attribution")
    })  # fmt: skip
    body = (
        "\n".join(f"- {c}" for c in credits)
        if credits
        else "No clip in this dataset requires attribution."
    )
    (out / "ATTRIBUTION.md").write_text(f"# Attribution\n\n{body}\n")
    licences = sorted(
        {r["license"].get("license_id") for r in ok if r["license"].get("license_id")}
    )
    spent = f"- Spent: ${report.spent_usd:.4f} of a ${spec.budget_usd:.2f} budget"
    lines = [
        "# Datasheet", "",
        f"- Clips: {len(ok)} kept, {sum(r['status'] == 'refused' for r in rows)} refused by the rights gate.",
        f"- Backends: {', '.join(spec.backends)}; licences: {', '.join(licences) or 'none'}.",
        spent + (f"; stopped: {report.stopped}." if report.stopped else "."),
        "- Every clip is synthetic (generated); `manifest.jsonl` carries each clip's request, QC and full licence record; `terms/` the backends' stated terms when the run began.",
        "", "| class | seconds | synthetic share |", "|---|---|---|",
        *(f"| {k} | {s:.1f} | {report.synthetic_share.get(k)} |" for k, s in sorted(report.seconds_by_class.items())),
    ]  # fmt: skip
    (out / "DATASHEET.md").write_text("\n".join(lines) + "\n")
    (out / "report.json").write_text(
        json.dumps(report.as_dict(), sort_keys=True, indent=2, default=str)
    )
