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

from datetime import date, datetime

from .base import UniformCorpus, register_corpus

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


#: The Sonniss Ring-2 adapter (ai_training_ok=False → quarantined by default).
SONNISS = register_corpus(
    UniformCorpus(
        name="sonniss",
        ring=2,
        default_license_id="Sonniss-GDC",
        source="sonniss",
        rights_verified=True,
    )
)
