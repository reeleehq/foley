"""Sonniss GameAudioGDC — a Ring-2, quarantined corpus.

Sonniss GameAudioGDC (report 11 §1.3) is a large, commercially-usable SFX drop,
BUT its license **prohibits using the audio to train AI/ML models** — and
CLAP-embedding + persisting a corpus into foley's index is exactly that kind of
derivation. So it is licensed ``Sonniss-GDC`` (``commercial_ok=True`` but
``ai_training_ok=False``) and lives in **Ring 2**: never fetched, never in the
default bootstrap rings, and refused by the fail-closed ingest gate unless the
operator passes explicit consent (``accept_ai_restricted=True``).

The user points the adapter at their own downloaded Sonniss tree; foley never
downloads or bundles it. The licence is versioned by download date: assert
``foley ingest --license Sonniss-GDC-2.0`` for a bundle downloaded on or after
2026-08-27 (:func:`sonniss_license_id` maps a date to the id). ``ingest`` refuses it
without consent for AI-restricted corpora: use ``ingest-library`` with a
``foley-license.toml`` (``license = "Sonniss-GDC-2.0"``, ``ai_training = true``).
``foley bootstrap`` reads the date itself, from a ``downloaded-on.txt``
(``YYYY-MM-DD``) in the bundle's root, which :func:`record_download_date` writes;
without one, or with one it cannot use, the clips get the unversioned id.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .base import ClipSpec, UniformCorpus, bulk_license, register_corpus

#: The licence id of a bundle no known version is said to govern.
SONNISS_GDC_UNVERSIONED = "Sonniss-GDC"

#: The Sonniss licence versions, as ``(effective date, licence id)``, oldest
#: first: a bundle is governed by the version in force on its DOWNLOAD date
#: (sonniss.com/gdc-bundle-license, "Which Version Applies"). Only versions
#: someone has read are listed; add a row when a newer one is read (foley#346).
SONNISS_GDC_VERSIONS: tuple[tuple[date, str], ...] = (
    (date(2026, 8, 27), "Sonniss-GDC-2.0"),
)


def _latest_today() -> date:
    """Today's date where it is latest (UTC+14), so a date written in one time zone is
    never "in the future" for a machine in another."""
    return datetime.now(timezone(timedelta(hours=14))).date()


def _download_day(value: "date | datetime | str") -> date:
    """``value`` as a day; ``ValueError`` when it is no date, or is after today."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip())
    day = value.date() if isinstance(value, datetime) else value
    if day > _latest_today():
        raise ValueError(f"the download date {day.isoformat()} is after today")
    return day


def sonniss_license_id(downloaded_on: "date | datetime | str | None") -> str:
    """The licence id for a Sonniss bundle downloaded on ``downloaded_on``.

    The unversioned ``Sonniss-GDC`` when the date is unknown or older than the
    oldest version read: nothing says which version governs it. A date after today
    raises ``ValueError``.

    >>> sonniss_license_id("2026-09-01"), sonniss_license_id("2026-08-26")
    ('Sonniss-GDC-2.0', 'Sonniss-GDC')
    >>> sonniss_license_id(None), sonniss_license_id("2026-09-01T10:00:00")
    ('Sonniss-GDC', 'Sonniss-GDC-2.0')
    """
    if not downloaded_on or (
        isinstance(downloaded_on, str) and not downloaded_on.strip()
    ):
        return SONNISS_GDC_UNVERSIONED
    day = _download_day(downloaded_on)
    in_force = [lid for effective, lid in SONNISS_GDC_VERSIONS if effective <= day]
    return in_force[-1] if in_force else SONNISS_GDC_UNVERSIONED


#: The file in a bundle's root that holds its download date (``YYYY-MM-DD``); foley never
#: downloads the bundle, so the person who did says when (:func:`record_download_date`).
DOWNLOAD_DATE_FILE = "downloaded-on.txt"


def record_download_date(
    root: "str | Path", on: "date | datetime | str | None" = None
) -> Path:
    """Write the download date of the Sonniss tree at ``root`` (today when ``on`` is
    ``None``), so ingest stamps the licence version in force that day (foley#346).
    A date after today raises ``ValueError`` and writes nothing.

    >>> import tempfile
    >>> d = tempfile.mkdtemp()
    >>> read_download_date(d) is None
    True
    >>> _ = record_download_date(d, "2026-09-01"); read_download_date(d)
    datetime.date(2026, 9, 1)
    """
    day = _download_day(date.today() if on is None else on)
    target = Path(root).expanduser() / DOWNLOAD_DATE_FILE
    target.write_text(day.isoformat() + "\n", encoding="utf-8")
    return target


def _read_date_file(root: "str | Path") -> "tuple[date | None, str | None]":
    """``(date, problem)`` of the tree at ``root``: the problem is set only when the date
    file is there and cannot be used."""
    target = Path(root).expanduser() / DOWNLOAD_DATE_FILE
    try:
        text = target.read_text(encoding="utf-8-sig")  # Notepad may add a mark
        return _download_day(date.fromisoformat(text.strip()[:10])), None
    except (FileNotFoundError, NotADirectoryError):
        return None, None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def read_download_date(root: "str | Path") -> "date | None":
    """The date recorded in the tree at ``root``; ``None`` when absent, unreadable or
    after today (the licence then stays the unversioned ``Sonniss-GDC``: fail closed on
    the version). ``foley bootstrap`` notes a file it could not use on every clip."""
    return _read_date_file(root)[0]


@dataclass
class SonnissCorpus(UniformCorpus):
    """The Sonniss bundle, licensed by the version in force on its recorded download date."""

    def iter_clips(self, root: str) -> Iterator[ClipSpec]:
        day, problem = _read_date_file(root)
        extra = {"license_id": sonniss_license_id(day)}
        if problem:
            extra["license_note"] = (
                f"{DOWNLOAD_DATE_FILE} is there but unusable ({problem}): the download "
                "date, so the licence version, is unknown"
            )
        for spec in super().iter_clips(root):
            yield ClipSpec(
                path=spec.path, source_id=spec.source_id, meta={**spec.meta, **extra}
            )

    def resolve_license(self, spec: ClipSpec):
        return bulk_license(
            source=self.source,
            license_id=spec.meta.get("license_id", self.default_license_id),
            rights_verified=self.rights_verified,
            source_id=spec.source_id,
        )


#: The Sonniss Ring-2 adapter (ai_training_ok=False → quarantined by default).
SONNISS = register_corpus(
    SonnissCorpus(
        name="sonniss",
        ring=2,
        default_license_id=SONNISS_GDC_UNVERSIONED,
        source="sonniss",
        rights_verified=True,
    )
)
