# foley.sources.sonniss

Sonniss GameAudioGDC — a Ring-2, quarantined corpus.

Sonniss GameAudioGDC (report 11 §1.3) is a large, commercially-usable SFX drop,
BUT its license **prohibits using the audio to train AI/ML models** — and
CLAP-embedding + persisting a corpus into foley’s index is exactly that kind of
derivation. So it is licensed `Sonniss-GDC` (`commercial_ok=True` but
`ai_training_ok=False`) and lives in **Ring 2**: never fetched, never in the
default bootstrap rings, and refused by the fail-closed ingest gate unless the
operator passes explicit consent (`accept_ai_restricted=True`).

The user points the adapter at their own downloaded Sonniss tree; foley never
downloads or bundles it. The licence is versioned by download date: assert
`foley ingest --license Sonniss-GDC-2.0` for a bundle downloaded on or after
2026-08-27 ([`sonniss_license_id()`](#foley.sources.sonniss.sonniss_license_id) maps a date to the id). `ingest` refuses it
without consent for AI-restricted corpora: use `ingest-library` with a
`foley-license.toml` (`license = "Sonniss-GDC-2.0"`, `ai_training = true`).
`foley bootstrap` reads the date itself, from a `downloaded-on.txt`
(`YYYY-MM-DD`) in the bundle’s root, which [`record_download_date()`](#foley.sources.sonniss.record_download_date) writes;
without one, or with one it cannot use, the clips get the unversioned id.

### Module Attributes

| [`SONNISS_GDC_UNVERSIONED`](#foley.sources.sonniss.SONNISS_GDC_UNVERSIONED)   | The licence id of a bundle no known version is said to govern.                                                                                                                                                        |
|----------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`SONNISS_GDC_VERSIONS`](#foley.sources.sonniss.SONNISS_GDC_VERSIONS)      | The Sonniss licence versions, as `(effective date, licence id)`, oldest first: a bundle is governed by the version in force on its DOWNLOAD date (sonniss.com/gdc-bundle-license, "Which Version Applies").           |
| [`DOWNLOAD_DATE_FILE`](#foley.sources.sonniss.DOWNLOAD_DATE_FILE)        | The file in a bundle's root that holds its download date (`YYYY-MM-DD`); foley never downloads the bundle, so the person who did says when ([`record_download_date()`](#foley.sources.sonniss.record_download_date)). |
| [`SONNISS`](#foley.sources.sonniss.SONNISS)                   | The Sonniss Ring-2 adapter (ai_training_ok=False → quarantined by default).                                                                                                                                           |

### Functions

| [`read_download_date`](#foley.sources.sonniss.read_download_date)(root)          | The date recorded in the tree at `root`; `None` when absent, unreadable or after today (the licence then stays the unversioned `Sonniss-GDC`: fail closed on the version).   |
|------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`record_download_date`](#foley.sources.sonniss.record_download_date)(root[, on])  | Write the download date of the Sonniss tree at `root` (today when `on` is `None`), so ingest stamps the licence version in force that day (foley#346).                       |
| [`sonniss_license_id`](#foley.sources.sonniss.sonniss_license_id)(downloaded_on) | The licence id for a Sonniss bundle downloaded on `downloaded_on`.                                                                                                           |

### Classes

| [`SonnissCorpus`](#foley.sources.sonniss.SonnissCorpus)(name, ring, ...[, ...])   | The Sonniss bundle, licensed by the version in force on its recorded download date.   |
|------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|

### foley.sources.sonniss.DOWNLOAD_DATE_FILE *= 'downloaded-on.txt'*

The file in a bundle’s root that holds its download date (`YYYY-MM-DD`); foley never
downloads the bundle, so the person who did says when ([`record_download_date()`](#foley.sources.sonniss.record_download_date)).

### foley.sources.sonniss.SONNISS *= SonnissCorpus(name='sonniss', ring=2, default_license_id='Sonniss-GDC', source='sonniss', rights_verified=True, tag_hints_from_path=False)*

The Sonniss Ring-2 adapter (ai_training_ok=False → quarantined by default).

### foley.sources.sonniss.SONNISS_GDC_UNVERSIONED *= 'Sonniss-GDC'*

The licence id of a bundle no known version is said to govern.

### foley.sources.sonniss.SONNISS_GDC_VERSIONS *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[date](https://docs.python.org/3/library/datetime.html#datetime.date), [str](https://docs.python.org/3/builtins/stdtypes.html#str)], ...]* *= ((datetime.date(2026, 8, 27), 'Sonniss-GDC-2.0'),)*

The Sonniss licence versions, as `(effective date, licence id)`, oldest
first: a bundle is governed by the version in force on its DOWNLOAD date
(sonniss.com/gdc-bundle-license, “Which Version Applies”). Only versions
someone has read are listed; add a row when a newer one is read (foley#346).

### *class* foley.sources.sonniss.SonnissCorpus(name, ring, default_license_id, source, rights_verified=True, tag_hints_from_path=False)

Bases: [`UniformCorpus`](foley.sources.base.html.md#foley.sources.base.UniformCorpus)

The Sonniss bundle, licensed by the version in force on its recorded download date.

#### iter_clips(root)

Yield one `ClipSpec` per audio file under `root`.

When `tag_hints_from_path` is set, the clip’s parent folder names
(relative to `root`) are carried in `meta['tag_hints']` — corpora like
FoleySet encode a Foley taxonomy in their directory structure.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`ClipSpec`](foley.sources.base.html.md#foley.sources.base.ClipSpec)]

#### resolve_license(spec)

Stamp the corpus’s uniform license (derived via the licensing SSOT).

### foley.sources.sonniss.read_download_date(root)

The date recorded in the tree at `root`; `None` when absent, unreadable or
after today (the licence then stays the unversioned `Sonniss-GDC`: fail closed on
the version). `foley bootstrap` notes a file it could not use on every clip.

* **Return type:**
  [`date`](https://docs.python.org/3/library/datetime.html#datetime.date) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### foley.sources.sonniss.record_download_date(root, on=None)

Write the download date of the Sonniss tree at `root` (today when `on` is
`None`), so ingest stamps the licence version in force that day (foley#346).
A date after today raises `ValueError` and writes nothing.

```pycon
>>> import tempfile
>>> d = tempfile.mkdtemp()
>>> read_download_date(d) is None
True
>>> _ = record_download_date(d, "2026-09-01"); read_download_date(d)
datetime.date(2026, 9, 1)
```

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### foley.sources.sonniss.sonniss_license_id(downloaded_on)

The licence id for a Sonniss bundle downloaded on `downloaded_on`.

The unversioned `Sonniss-GDC` when the date is unknown or older than the
oldest version read: nothing says which version governs it. A date after today
raises `ValueError`.

```pycon
>>> sonniss_license_id("2026-09-01"), sonniss_license_id("2026-08-26")
('Sonniss-GDC-2.0', 'Sonniss-GDC')
>>> sonniss_license_id(None), sonniss_license_id("2026-09-01T10:00:00")
('Sonniss-GDC', 'Sonniss-GDC-2.0')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
