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
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .base import ClipSpec, UniformCorpus, bulk_license, register_corpus

#: The Sonniss licence versions, as ``(effective date, licence id)``, oldest
#: first: a bundle is governed by the version in force on its DOWNLOAD date
#: (sonniss.com/gdc-bundle-license, "Which Version Applies"). Only versions
#: someone has read are listed; add a row when a newer one is read (foley#346).
SONNISS_GDC_VERSIONS: tuple[tuple[date, str], ...] = (
    (date(2026, 8, 27), "Sonniss-GDC-2.0"),
)


def sonniss_license_id(downloaded_on: "date | datetime | str | None") -> str:
    """The licence id for a Sonniss bundle downloaded on ``downloaded_on``.

    The unversioned ``Sonniss-GDC`` when the date is unknown or older than the
    oldest version read: nothing says which version governs it.

    >>> sonniss_license_id("2026-09-01"), sonniss_license_id("2026-08-26")
    ('Sonniss-GDC-2.0', 'Sonniss-GDC')
    >>> sonniss_license_id(None), sonniss_license_id("2026-09-01T10:00:00")
    ('Sonniss-GDC', 'Sonniss-GDC-2.0')
    """
    if isinstance(downloaded_on, str):
        downloaded_on = downloaded_on.strip() and datetime.fromisoformat(downloaded_on)
    if not downloaded_on:
        return "Sonniss-GDC"
    day = downloaded_on.date() if isinstance(downloaded_on, datetime) else downloaded_on
    in_force = [lid for effective, lid in SONNISS_GDC_VERSIONS if effective <= day]
    return in_force[-1] if in_force else "Sonniss-GDC"


#: The file in a bundle's root that holds its download date (``YYYY-MM-DD``); foley never
#: downloads the bundle, so the person who did says when (:func:`record_download_date`).
DOWNLOAD_DATE_FILE = "downloaded-on.txt"


def record_download_date(
    root: "str | Path", on: "date | datetime | str | None" = None
) -> Path:
    """Write the download date of the Sonniss tree at ``root`` (today when ``on`` is
    ``None``), so ingest stamps the licence version in force that day (foley#346).

    >>> import tempfile
    >>> d = tempfile.mkdtemp()
    >>> read_download_date(d) is None
    True
    >>> _ = record_download_date(d, "2026-09-01"); read_download_date(d)
    datetime.date(2026, 9, 1)
    """
    if on is None:
        on = date.today()
    day = on.date() if isinstance(on, datetime) else on
    day = date.fromisoformat(day) if isinstance(day, str) else day
    target = Path(root).expanduser() / DOWNLOAD_DATE_FILE
    target.write_text(day.isoformat() + "\n", encoding="utf-8")
    return target


def read_download_date(root: "str | Path") -> "date | None":
    """The date recorded in the tree at ``root``; ``None`` when absent or unreadable
    (the licence then stays the unversioned ``Sonniss-GDC``: fail closed on the version)."""
    try:
        text = (Path(root).expanduser() / DOWNLOAD_DATE_FILE).read_text(
            encoding="utf-8"
        )
        return date.fromisoformat(text.strip()[:10])
    except (OSError, ValueError):
        return None


@dataclass
class SonnissCorpus(UniformCorpus):
    """The Sonniss bundle, licensed by the version in force on its recorded download date."""

    def iter_clips(self, root: str) -> Iterator[ClipSpec]:
        license_id = sonniss_license_id(read_download_date(root))
        for spec in super().iter_clips(root):
            yield ClipSpec(
                path=spec.path,
                source_id=spec.source_id,
                meta={**spec.meta, "license_id": license_id},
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
        default_license_id="Sonniss-GDC",
        source="sonniss",
        rights_verified=True,
    )
)
