"""A header-only, resumable inventory of a local folder of audio files (#329).

One row per file, from container headers alone (no decode, no vectors, no licence
sidecar), so a library of tens of thousands of files is scanned in minutes and a rescan
only re-reads what changed. Compare :func:`foley.index.ingest.ingest_folder`, the heavy
pass that decodes and embeds: the inventory is the cheap first pass before it.

>>> import tempfile, pathlib
>>> root = pathlib.Path(tempfile.mkdtemp())
>>> _ = (root / "a.txt").write_text("not audio")
>>> list(scan_folder(root))  # only audio extensions are listed
[]

A row carries what the headers say: the file's identity (``path`` relative to the root,
``size``, ``mtime_ns``), its audio facts (:func:`foley.audio_headers.read_audio_header`),
foley's fields from ``bext`` / iXML / ``LIST-INFO``
(:func:`foley.embedded_metadata.fields_from_chunks`), the WAV's cue points with their
labels, and, for the other formats, the tags ``mutagen`` reads (ID3, Vorbis comments,
AIFF / FLAC / MP4 atoms) when it is installed (the ``foley[tags]`` extra).

**Resume.** ``scan_folder(root, previous=rows)`` yields the previous row, untouched,
for each file whose resume key (``path``, ``size``, ``mtime_ns``) matches, and reads
the headers of the rest. :func:`update_inventory` applies a scan to any ``MutableMapping``
(a dict, a ``dol`` store, a :class:`JsonlStore`) and reports what it added, kept, changed
and removed.

**Identity.** ``partial_id`` is a cheap pre-key (:func:`partial_content_id`: the size plus
the first and last 64 KiB hashed). It survives renames, but two files of equal length
whose head and tail are silent can share it, so it is **not** a record id: a later pass
hashes the full content of files that share a ``partial_id`` before one is promoted to a
:class:`~foley.base.SoundRecord`. Swap the function with ``id_fn=``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

from ..audio_headers import read_audio_header
from ..embedded_metadata import (
    fields_from_chunks,
    read_cue_points,
    read_metadata_chunks,
)

#: Extensions listed by default (lower-case, with the dot).
AUDIO_EXTENSIONS = frozenset(
    {".wav", ".wave", ".bwf", ".aif", ".aiff", ".aifc", ".flac", ".mp3", ".ogg", ".opus", ".m4a"}
)

#: Extensions whose chunks :mod:`foley.embedded_metadata` walks (RIFF WAVE).
RIFF_EXTENSIONS = frozenset({".wav", ".wave", ".bwf"})

#: How much of each end of a file :func:`partial_content_id` hashes.
PARTIAL_ID_WINDOW_BYTES = 64 * 1024

#: The extra that provides the tag reader, quoted when it is needed and absent.
TAGS_EXTRA = "foley[tags]"

#: ``mutagen`` easy-tag names -> foley fields (the first present caption wins).
_TAG_TO_CAPTION = ("comment", "description", "title")
_TAG_TO_TAGS = ("keywords", "genre")


class MissingTagReaderError(ImportError):
    """``mutagen`` is needed to read tags and is not installed."""


def _missing_reader() -> MissingTagReaderError:
    return MissingTagReaderError(
        "Reading ID3 / Vorbis / AIFF / FLAC tags needs mutagen: "
        f"install the {TAGS_EXTRA!r} extra (or mutagen itself)."
    )


def _mutagen_installed() -> bool:
    return importlib.util.find_spec("mutagen") is not None


def partial_content_id(path, size: int, *, window: int = PARTIAL_ID_WINDOW_BYTES) -> str:
    """``sha1`` of the size and the first and last ``window`` bytes: a cheap pre-key.

    >>> import tempfile, os
    >>> fd, name = tempfile.mkstemp(); os.write(fd, b"abc"); os.close(fd)
    3
    >>> partial_content_id(name, 3) == partial_content_id(name, 3)
    True
    """
    digest = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        digest.update(f.read(window))
        if size > window:
            f.seek(max(window, size - window))
            digest.update(f.read(window))
    return digest.hexdigest()


def read_tags(path) -> "dict[str, list[str]]":
    """The tags ``mutagen`` finds in ``path`` as ``{name: [text, ...]}`` (``{}`` for none).

    Raises :class:`MissingTagReaderError` (an ``ImportError`` naming the extra) when
    ``mutagen`` is not installed.
    """
    try:
        import mutagen
    except ImportError as exc:
        raise _missing_reader() from exc
    audio = mutagen.File(os.fspath(path), easy=True)
    if audio is None or not audio.tags:
        return {}
    return {
        str(key): [str(v) for v in values]
        for key, values in audio.tags.items()
        if values
    }


def _fields_from_tags(tags: Mapping[str, list]) -> dict:
    """foley's ``caption`` and ``tags`` from reader tags (what a file's own text says)."""
    out: dict = {}
    for key in _TAG_TO_CAPTION:
        if tags.get(key):
            out["caption"] = tags[key][0]
            break
    words = [w for key in _TAG_TO_TAGS for w in tags.get(key, [])]
    if words:
        out["tags"] = words
    return out


@dataclass
class InventoryRow:
    """One file of the inventory: identity, header facts and embedded text.

    ``key`` is the resume key; ``fields`` are foley's names for the descriptive text
    (``caption``, ``tags``, ``ucs_*``, ...), ready to promote to a ``SoundRecord``.
    """

    path: str
    size: int
    mtime_ns: int
    partial_id: str = ""
    header: dict = field(default_factory=dict)
    fields: dict = field(default_factory=dict)
    cues: list = field(default_factory=list)
    tags: dict = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def key(self) -> tuple:
        """The resume key: a file whose ``(path, size, mtime_ns)`` match is unchanged."""
        return (self.path, self.size, self.mtime_ns)

    def to_dict(self) -> dict:
        """A JSON-ready dict (:meth:`from_dict` is its inverse)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping) -> "InventoryRow":
        """A row from :meth:`to_dict`'s output (unknown keys are ignored)."""
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})


def _use_tags(tags: Optional[bool]) -> bool:
    """Whether to read tags: ``True`` requires ``mutagen``, ``None`` uses it if installed."""
    if tags is None:
        return _mutagen_installed()
    if tags and not _mutagen_installed():
        raise _missing_reader()
    return bool(tags)


def read_row(
    path,
    *,
    root,
    id_fn: Callable[[Path, int], str] = partial_content_id,
    tags: Optional[bool] = None,
) -> InventoryRow:
    """The inventory row for one file (headers only). A damaged file gives ``error=``."""
    path = Path(path)
    stat = path.stat()
    row = InventoryRow(
        path=path.relative_to(root).as_posix(),
        size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
    )
    try:
        row.partial_id = id_fn(path, stat.st_size)
        row.header = read_audio_header(path)
        if path.suffix.lower() in RIFF_EXTENSIONS:
            row.fields = fields_from_chunks(read_metadata_chunks(path))
            row.cues = read_cue_points(path)
        elif _use_tags(tags):
            row.tags = read_tags(path)
            row.fields = _fields_from_tags(row.tags)
    except MissingTagReaderError:
        raise
    except Exception as exc:  # one bad file must not stop a scan of thousands
        row.error = f"{type(exc).__name__}: {exc}"
    return row


def _row_of(item) -> InventoryRow:
    return item if isinstance(item, InventoryRow) else InventoryRow.from_dict(item)


def _by_path(previous) -> "Mapping[str, Any]":
    """``previous`` (a mapping of path -> row, or an iterable of rows) keyed by path."""
    if previous is None:
        return {}
    if isinstance(previous, Mapping):
        return previous
    return {_row_of(r).path: r for r in previous}


def scan_folder(
    root,
    *,
    previous=None,
    id_fn: Callable[[Path, int], str] = partial_content_id,
    extensions: Iterable[str] = AUDIO_EXTENSIONS,
    tags: Optional[bool] = None,
) -> Iterator[InventoryRow]:
    """Yield one :class:`InventoryRow` per audio file under ``root``, headers only.

    Args:
        root: The folder to walk (recursively, in sorted order; hidden files and
            folders are skipped).
        previous: Rows from an earlier scan (a mapping ``path -> row`` or an iterable
            of rows). A file whose resume key still matches yields its previous row
            untouched, with no read of the file.
        id_fn: ``id_fn(path, size) -> str`` for ``partial_id`` (a cheap pre-key, see the
            module docs).
        extensions: Lower-case extensions to list.
        tags: ``None`` reads ``mutagen`` tags when it is installed; ``True`` requires
            it (:class:`MissingTagReaderError` when absent); ``False`` never reads tags.
    """
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(root)
    _use_tags(tags)  # fail fast on a required but missing reader
    known = _by_path(previous)
    wanted = {e.lower() for e in extensions}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or Path(name).suffix.lower() not in wanted:
                continue
            path = Path(dirpath, name)
            rel = path.relative_to(root).as_posix()
            old = known.get(rel)
            if old is not None:
                stat = path.stat()
                if _row_of(old).key == (rel, stat.st_size, stat.st_mtime_ns):
                    yield _row_of(old)
                    continue
            yield read_row(path, root=root, id_fn=id_fn, tags=tags)


@dataclass
class InventoryReport:
    """What :func:`update_inventory` did: counts of paths added, kept, changed, removed."""

    added: int = 0
    kept: int = 0
    changed: int = 0
    removed: int = 0


def update_inventory(
    store: MutableMapping, root, *, prune: bool = True, **scan_options
) -> InventoryReport:
    """Rescan ``root`` into ``store`` (``path -> row dict``), re-reading only what changed.

    ``store`` is any ``MutableMapping`` (a dict, a ``dol`` store, :class:`JsonlStore`).
    Files gone from disk are removed unless ``prune=False``. ``scan_options`` go to
    :func:`scan_folder`.
    """
    report = InventoryReport()
    seen = set()
    previous = {path: store[path] for path in store}
    for row in scan_folder(root, previous=previous, **scan_options):
        seen.add(row.path)
        if row.path not in previous:
            report.added += 1
        elif _row_of(previous[row.path]).key == row.key and (
            _row_of(previous[row.path]).to_dict() == row.to_dict()
        ):
            report.kept += 1
            continue
        else:
            report.changed += 1
        store[row.path] = row.to_dict()
    if prune:
        for path in set(previous) - seen:
            del store[path]
            report.removed += 1
    return report


class JsonlStore(MutableMapping):
    """A ``path -> row dict`` mapping kept in one JSON-lines file, written on :meth:`save`.

    The smallest durable store for :func:`update_inventory`; use any other
    ``MutableMapping`` (a ``dol`` store over a database, say) for more.
    """

    def __init__(self, filepath) -> None:
        self.filepath = Path(filepath)
        self._rows: dict = {}
        if self.filepath.exists():
            with self.filepath.open() as f:
                for line in f:
                    if line.strip():
                        row = json.loads(line)
                        self._rows[row["path"]] = row

    def __getitem__(self, path):
        return self._rows[path]

    def __setitem__(self, path, row) -> None:
        self._rows[path] = row

    def __delitem__(self, path) -> None:
        del self._rows[path]

    def __iter__(self):
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def save(self) -> None:
        """Write every row, one JSON object per line, sorted by path."""
        tmp = self.filepath.with_suffix(self.filepath.suffix + ".tmp")
        with tmp.open("w") as f:
            for path in sorted(self._rows):
                f.write(json.dumps(self._rows[path], sort_keys=True) + "\n")
        tmp.replace(self.filepath)
