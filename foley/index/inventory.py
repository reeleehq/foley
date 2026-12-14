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

**One open.** A file is opened once for its id, header, metadata chunks and cue points
(a RIFF's chunks are walked once), which matters on a network drive. A custom ``id_fn``
opens it again for itself, and ``mutagen`` opens a non-RIFF file for its tags.

**Identity.** ``partial_id`` is a cheap pre-key (:func:`partial_content_id`: the size plus
the first and last 64 KiB hashed). It survives renames, but two files of equal length
whose head and tail are silent can share it, so it is **not** a record id. On request,
:func:`hash_shared` reads the whole content, in chunks, of just the files that share a
``partial_id`` and keeps the ``sha256`` in the row (so a rescan skips it). Swap the
pre-key function with ``id_fn=``.

**Promotion.** :func:`promote` turns a row into a :class:`PromotedRecord` (a
:class:`~foley.base.SoundRecord` that also carries the file's ``cues``): fail-closed on
licence, which comes only from the folder's sidecar (:mod:`foley.index.license_sidecar`),
never from what the file's own text claims. A cue point is not a record of its own until
a consumer asks for segments.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import importlib.util
import inspect
import itertools
import json
import os
import stat as _stat
import tempfile
import time
import uuid
import weakref
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

from ..audio_headers import read_audio_header
from ..base import SoundRecord
from ..embedded_metadata import (
    READ_FIELDS,
    fields_from_chunks,
    iter_riff_chunks,
    read_cue_points,
    read_metadata_chunks,
)
from .license_sidecar import as_walked, sidecar_license

#: Extensions listed by default (lower-case, with the dot).
AUDIO_EXTENSIONS = frozenset(
    {
        ".wav",
        ".wave",
        ".bwf",
        ".aif",
        ".aiff",
        ".aifc",
        ".flac",
        ".mp3",
        ".ogg",
        ".opus",
        ".m4a",
    }
)

#: Extensions whose chunks :mod:`foley.embedded_metadata` walks (RIFF WAVE).
RIFF_EXTENSIONS = frozenset({".wav", ".wave", ".bwf"})

#: How much of each end of a file :func:`partial_content_id` hashes.
PARTIAL_ID_WINDOW_BYTES = 64 * 1024

#: How many bytes :func:`full_content_hash` reads at a time (a library file may be gigabytes).
CONTENT_HASH_CHUNK_BYTES = 1024 * 1024

#: The extra that provides the tag reader, quoted when it is needed and absent.
TAGS_EXTRA = "foley[tags]"

#: Tag names (ID3 frame ids, MP4 atoms, Vorbis keys) -> one vocabulary, lower-case.
TAG_NAMES = {
    "TIT2": "title",
    "COMM": "comment",
    "TCON": "genre",
    "TKEY": "keywords",
    "\xa9nam": "title",
    "\xa9cmt": "comment",
    "\xa9gen": "genre",
    "desc": "description",
}

#: The tag names that become foley's ``caption`` (first present wins) and ``tags``.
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


def _opened(path):
    """``path`` opened for binary reading, or an already open file as it is (not closed)."""
    return contextlib.nullcontext(path) if hasattr(path, "read") else open(path, "rb")


def partial_content_id(
    path, size: int, *, window: int = PARTIAL_ID_WINDOW_BYTES
) -> str:
    """``sha1`` of the size and the first and last ``window`` bytes: a cheap pre-key.

    >>> import tempfile, os
    >>> fd, name = tempfile.mkstemp(); os.write(fd, b"abc"); os.close(fd)
    3
    >>> partial_content_id(name, 3) == partial_content_id(name, 3)
    True

    ``path`` may also be an open binary file (read from its start, left open), so a reader
    that has the file open anyway does not open it again.
    """
    digest = hashlib.sha1(str(size).encode())
    with _opened(path) as f:
        f.seek(0)
        digest.update(f.read(window))
        if size > window:
            f.seek(max(window, size - window))
            digest.update(f.read(window))
    return digest.hexdigest()


def _text_values(value) -> "list[str]":
    """The text of a tag value: a list of strings, or an ID3 text frame's ``.text``;
    binary frames (pictures, ...) give ``[]``."""
    if hasattr(value, "text"):
        value = value.text
    if isinstance(value, (str, int, float)):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [
        str(v).strip()
        for v in value
        if isinstance(v, (str, int, float)) and str(v).strip()
    ]


def read_tags(path) -> "dict[str, list[str]]":
    """The text tags ``mutagen`` finds in ``path`` as ``{name: [text, ...]}`` (``{}`` for none).

    Names are one vocabulary across formats (:data:`TAG_NAMES`: ID3 ``TIT2`` and
    MP4 ``\xa9nam`` are ``title``, ``COMM`` / ``\xa9cmt`` ``comment``, ...; Vorbis
    comment keys are lower-cased). Pictures and other binary frames are skipped.

    Raises :class:`MissingTagReaderError` (an ``ImportError`` naming the extra) when
    ``mutagen`` is not installed.
    """
    try:
        import mutagen
    except ImportError as exc:
        raise _missing_reader() from exc
    audio = mutagen.File(os.fspath(path))
    if audio is None or not audio.tags:
        return {}
    out: "dict[str, list[str]]" = {}
    for key, value in audio.tags.items():
        frame_id = str(key).split(":", 1)[
            0
        ]  # ID3 keys carry a description: "COMM::eng"
        name = TAG_NAMES.get(frame_id) or TAG_NAMES.get(str(key)) or str(key).lower()
        values = _text_values(value)
        if values:
            out.setdefault(name, []).extend(values)
    return out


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
    #: ``sha256`` of the whole file: ``None`` until :func:`hash_shared` (or :func:`promote`)
    #: computes it. It lives in the row, so it is kept while the file's resume key
    #: matches and dropped with the row when the file changes: that is its cache.
    content_sha256: Optional[str] = None
    #: How the row was read (the id function's name, whether tags were read): a
    #: rescan re-reads a row read differently from how it is asked to now.
    read_with: dict = field(default_factory=dict)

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


def _id_fn_name(id_fn) -> str:
    """A name for ``id_fn`` that every process gives the same function, where one exists.

    A row read with another id function is re-read, so the name must not change
    between runs for the same function (a ``partial``'s repr carries a memory
    address) nor be shared by two different ones (every lambda is ``<lambda>``,
    two instances share a method's name). A module-level function is named by its
    module and name (a function defined in ``__main__``, a script or ``python -c``,
    has no lasting name and counts as a local one; this module's own functions by their name alone, as stores
    written before named them), a ``partial`` by its function and arguments. A
    lambda, a local function, a bound method, a callable object, or a partial with
    an argument that has no lasting repr gets a name valid in this process only
    (a random run id and a per-object token, never an ``id()``, which a freed
    object hands on), so its rows are re-read on the next run, never reused.

    >>> _id_fn_name(partial_content_id)
    'partial_content_id'
    >>> _id_fn_name(functools.partial(partial_content_id, window=4096))
    'partial_content_id(window=4096)'
    >>> _id_fn_name(lambda p, n: "x") == _id_fn_name(lambda p, n: "x")
    False
    """

    def ephemeral(label: str) -> str:
        try:
            token = _EPHEMERAL.setdefault(id_fn, next(_TOKENS))
        except TypeError:  # not weak-referenceable: a name no other read shares
            token = next(_TOKENS)
        return f"{label}#{_RUN_ID}-{token}"

    if isinstance(id_fn, functools.partial):
        args = [repr(a) for a in id_fn.args]
        args += [f"{k}={v!r}" for k, v in sorted(id_fn.keywords.items())]
        if any(
            " at 0x" in a for a in args
        ):  # an object's default repr: no lasting name
            return ephemeral(f"{_id_fn_name(id_fn.func)}(...)")
        return f"{_id_fn_name(id_fn.func)}({', '.join(args)})"
    name = getattr(id_fn, "__qualname__", None)
    if name is None or "<" in name or inspect.ismethod(id_fn):
        return ephemeral(name or type(id_fn).__qualname__)
    module = getattr(id_fn, "__module__", None)
    if (
        module == "__main__"
    ):  # two scripts' ``f`` are two functions: read again each run
        return ephemeral(name)
    return name if module in (None, __name__) else f"{module}.{name}"


#: Process-local names of id functions without a lasting one: a random id for this
#: run (a counter alone restarts at 1 in the next process) and a per-object token.
_RUN_ID = uuid.uuid4().hex[:8]
_EPHEMERAL: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_TOKENS = itertools.count(1)


def _signature(id_fn, tags_on: bool, path) -> dict:
    """How a file is read now: the id function and, for a non-RIFF file, tags on or off."""
    riff = Path(path).suffix.lower() in RIFF_EXTENSIONS
    return {
        "id_fn": _id_fn_name(id_fn),
        "tags": False if riff else tags_on,
    }


def read_row(
    path,
    *,
    root,
    id_fn: Callable[[Path, int], str] = partial_content_id,
    tags: Optional[bool] = None,
) -> InventoryRow:
    """The inventory row for one file (headers only). A damaged or vanished file gives
    a row with ``error=`` set instead of raising."""
    path = Path(path)
    rel = path.relative_to(root).as_posix()
    tags_on = _use_tags(tags)
    try:
        stat = path.stat()
    except OSError as exc:  # a dangling symlink, a file deleted mid-scan
        return InventoryRow(rel, 0, 0, error=f"{type(exc).__name__}: {exc}")
    if not _stat.S_ISREG(stat.st_mode):  # a FIFO would block the open forever
        return InventoryRow(rel, 0, 0, error="not a regular file")
    row = InventoryRow(
        path=rel,
        size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        read_with=_signature(id_fn, tags_on, path),
    )
    riff = path.suffix.lower() in RIFF_EXTENSIONS
    try:
        with open(path, "rb") as f:  # the one open of the header pass (tags aside)
            row.partial_id = (
                partial_content_id(f, stat.st_size)
                if id_fn is partial_content_id  # a custom id_fn opens the file itself
                else id_fn(path, stat.st_size)
            )
            if riff:
                chunks = list(iter_riff_chunks(f))  # walked once, read three ways
                row.header = read_audio_header(f, chunks=chunks)
                row.fields = fields_from_chunks(
                    read_metadata_chunks(f, chunks=chunks), fields=READ_FIELDS
                )
                row.cues = read_cue_points(f, chunks=chunks)
            else:
                row.header = read_audio_header(f)
        if not riff and tags_on:
            row.tags = read_tags(path)
            row.fields = _fields_from_tags(row.tags)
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


def _dotted(extensions: Iterable[str]) -> "set[str]":
    """Lower-case extensions with their dot (``"WAV"`` and ``".wav"`` both mean ``.wav``)."""
    return {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}


def scan_folder(
    root,
    *,
    previous=None,
    id_fn: Callable[[Path, int], str] = partial_content_id,
    extensions: Iterable[str] = AUDIO_EXTENSIONS,
    tags: Optional[bool] = None,
    unreadable: Optional[list] = None,
) -> Iterator[InventoryRow]:
    """Yield one :class:`InventoryRow` per audio file under ``root``, headers only.

    Args:
        root: The folder to walk (recursively, in sorted order; hidden files and
            folders are skipped).
        previous: Rows from an earlier scan (a mapping ``path -> row`` or an iterable
            of rows). A file whose resume key still matches, which was read without
            error and the way it is asked to be read now (same ``id_fn``, tags on or
            off), yields its previous row untouched, with no read of the file.
        id_fn: ``id_fn(path, size) -> str`` for ``partial_id`` (a cheap pre-key, see the
            module docs).
        extensions: Extensions to list (with or without the dot, any case).
        tags: ``None`` reads ``mutagen`` tags when it is installed; ``True`` requires
            it (:class:`MissingTagReaderError` when absent); ``False`` never reads tags.
        unreadable: A list that receives the folders ``os.walk`` could not read, as
            paths relative to ``root`` (so a caller does not mistake them for deleted).
    """
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(root)
    tags_on = _use_tags(tags)  # fail fast on a required but missing reader
    known = _by_path(previous)
    wanted = _dotted(extensions)

    def _skip(err: OSError) -> None:
        if unreadable is not None:
            unreadable.append(Path(err.filename or root).relative_to(root).as_posix())

    for dirpath, dirnames, filenames in os.walk(root, onerror=_skip):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or Path(name).suffix.lower() not in wanted:
                continue
            path = Path(dirpath, name)
            rel = path.relative_to(root).as_posix()
            old = known.get(rel)
            if old is not None:
                old = _row_of(old)
                try:
                    stat = path.stat()
                except OSError:
                    stat = None
                if (
                    stat is not None
                    and old.error is None
                    and old.key == (rel, stat.st_size, stat.st_mtime_ns)
                    and old.read_with == _signature(id_fn, tags_on, path)
                ):
                    yield old
                    continue
            yield read_row(path, root=root, id_fn=id_fn, tags=tags)


class InventoryRootError(ValueError):
    """The store was built from another folder than the one being scanned (a wrong path,
    or a library that moved: ``rebase_root=True`` adopts the new one)."""


@dataclass
class InventoryReport:
    """What :func:`update_inventory` did: counts of paths added, kept, changed, removed.

    ``unreadable`` lists the folders that could not be read (their rows were left
    alone); ``pruned`` is ``False`` when pruning was refused (see :func:`update_inventory`).
    """

    added: int = 0
    kept: int = 0
    changed: int = 0
    removed: int = 0
    unreadable: list = field(default_factory=list)
    pruned: bool = True


def _under(path: str, folders: Iterable[str]) -> bool:
    """Whether ``path`` lies inside one of ``folders`` (relative posix paths; ``"."`` is the root)."""
    return any(f in (".", "") or path == f or path.startswith(f + "/") for f in folders)


#: Seconds between two saves of a store that can :meth:`~JsonlStore.save` during a scan
#: (time, not rows: a save rewrites the whole store, so a row count grows quadratically).
DEFAULT_CHECKPOINT_SECONDS = 30.0


class _Checkpoint:
    """Saves a store at most every ``seconds`` while rows are written (``None``: never)."""

    def __init__(self, store, seconds: Optional[float]) -> None:
        self.save = getattr(store, "save", None) if seconds is not None else None
        self.seconds, self.last = seconds, time.monotonic()

    def tick(self) -> None:
        if callable(self.save) and time.monotonic() - self.last >= self.seconds:
            self.save()
            self.last = time.monotonic()


def update_inventory(
    store: MutableMapping,
    root,
    *,
    prune: bool = True,
    checkpoint_seconds: Optional[float] = DEFAULT_CHECKPOINT_SECONDS,
    rebase_root: bool = False,
    **scan_options,
) -> InventoryReport:
    """Rescan ``root`` into ``store`` (``path -> row dict``), re-reading only what changed.

    ``store`` is any ``MutableMapping`` (a dict, a ``dol`` store, :class:`JsonlStore`).
    Files gone from disk are removed unless ``prune=False``, with two safeguards: rows
    under a folder the walk could not read are kept, and nothing is pruned when the scan
    found no file at all while the store has rows (an unmounted or emptied root looks
    like "everything was deleted"; the report says ``pruned=False``). A store that
    records its root (:class:`JsonlStore`) refuses another folder with
    :class:`InventoryRootError`, before reading or writing anything; ``rebase_root=True``
    adopts the new folder (the library moved). A store with a ``save`` method is saved at
    most every ``checkpoint_seconds`` (``None``: never here), so an interrupted scan keeps
    its progress. ``scan_options`` go to :func:`scan_folder`.
    """
    report = InventoryReport()
    seen = set()
    previous = {path: store[path] for path in store}
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(root)
    here = os.path.realpath(as_walked(root))
    keeps_root = hasattr(type(store), "inventory_root")  # records its root
    recorded = store.inventory_root if keeps_root else None
    if keeps_root and recorded is None and previous and not rebase_root:
        # a store saved before roots were recorded is this folder's only if some of its
        # rows are under it
        if not any((root / path).exists() for path in previous):
            raise InventoryRootError(
                f"the store holds rows but records no root, and none of them is under "
                f"{here}: nothing was read or written (rebase_root=True to adopt it)"
            )
    if recorded is not None and recorded != here and not rebase_root:
        raise InventoryRootError(
            f"the store was built from {recorded}, not {here}: nothing was read or "
            "written (rebase_root=True if the library moved)"
        )
    if keeps_root:
        # before the first row, so an interrupted scan keeps its guard
        store.inventory_root = here
    checkpoint = _Checkpoint(store, checkpoint_seconds)
    for row in scan_folder(
        root, previous=previous, unreadable=report.unreadable, **scan_options
    ):
        seen.add(row.path)
        if row.path not in previous:
            report.added += 1
        elif _row_of(previous[row.path]).to_dict() == row.to_dict():
            report.kept += 1
            continue
        else:
            report.changed += 1
        store[row.path] = row.to_dict()
        checkpoint.tick()
    if prune:
        if not seen and previous:
            report.pruned = False
        else:
            for path in set(previous) - seen:
                if not _under(path, report.unreadable):
                    del store[path]
                    report.removed += 1
    return report


class JsonlStore(MutableMapping):
    """A ``path -> row dict`` mapping kept in one JSON-lines file, written on :meth:`save`.

    The smallest durable store for :func:`update_inventory`; use any other
    ``MutableMapping`` (a ``dol`` store over a database, say) for more. It records the
    ``root`` it was built from (a first line ``{"_inventory": {"root": ...}}``, which an
    older reader would refuse as a row), and refuses a row whose ``path`` is not a string.
    :meth:`save` is atomic and durable: a uniquely named temporary file in the same
    folder, flushed and ``fsync``-ed, then renamed over the store.
    """

    #: The key of the header line that holds the store's own facts.
    HEADER_KEY = "_inventory"
    #: The folder the rows were scanned from (set by the first :func:`update_inventory`).
    inventory_root: Optional[str] = None

    def __init__(self, filepath) -> None:
        self.filepath = Path(filepath)
        self._rows: dict = {}
        if self.filepath.exists():
            with self.filepath.open() as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if isinstance(row, dict) and self.HEADER_KEY in row:
                        self.inventory_root = self._root_of(row[self.HEADER_KEY])
                        continue
                    self._check(row, line.strip()[:80])
                    self._rows[row["path"]] = row

    @staticmethod
    def _root_of(header) -> Optional[str]:
        root = header.get("root") if isinstance(header, dict) else None
        if root is not None and not isinstance(root, str):
            raise ValueError(f"not an inventory header: {header!r}"[:80])
        return root

    @staticmethod
    def _check(row, shown) -> None:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("path"), str)
            or not row["path"]
        ):
            raise ValueError(f"not an inventory row: {shown}")

    def __getitem__(self, path):
        return self._rows[path]

    def __setitem__(self, path, row) -> None:
        self._check(row, repr(row)[:80])
        self._rows[path] = row

    def __delitem__(self, path) -> None:
        del self._rows[path]

    def __iter__(self):
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def save(self) -> None:
        """Write the header and every row, one JSON object per line, sorted by path."""
        fd, name = tempfile.mkstemp(
            dir=self.filepath.parent, prefix=self.filepath.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w") as f:
                if self.inventory_root is not None:
                    header = {self.HEADER_KEY: {"root": self.inventory_root}}
                    f.write(json.dumps(header, sort_keys=True) + "\n")
                for path in sorted(self._rows):
                    f.write(json.dumps(self._rows[path], sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())
            try:  # mkstemp makes 0600: keep the store's own mode, else the umask's
                mode = self.filepath.stat().st_mode & 0o777
            except OSError:
                umask = os.umask(0)
                os.umask(umask)
                mode = 0o666 & ~umask
            os.chmod(name, mode)
            os.replace(name, self.filepath)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise


# --------------------------------------------------------------------------------------
# The full-content hash pass, on request
# --------------------------------------------------------------------------------------


def full_content_hash(path, *, chunk_bytes: int = CONTENT_HASH_CHUNK_BYTES) -> str:
    """``sha256`` of the whole file, read ``chunk_bytes`` at a time.

    >>> import tempfile, os
    >>> fd, name = tempfile.mkstemp(); os.write(fd, b"abc"); os.close(fd)
    3
    >>> full_content_hash(name)[:8]
    'ba7816bf'
    """
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk_bytes):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class HashReport:
    """What :func:`hash_shared` did, in counts of files.

    ``groups`` is the number of ``partial_id`` values shared by two files or more;
    ``hashed`` files were read in full now, ``cached`` already had their hash, and
    ``stale`` changed since the scan (rescan, then hash). ``duplicates`` lists the paths of
    each set of byte-identical files; ``collisions`` counts the ``partial_id`` groups whose
    files differ in content (the pre-key was not enough there).
    """

    groups: int = 0
    hashed: int = 0
    cached: int = 0
    stale: int = 0
    collisions: int = 0
    duplicates: list = field(default_factory=list)


def _require_same_root(store, root) -> None:
    recorded = getattr(store, "inventory_root", None)
    if recorded is not None and recorded != os.path.realpath(root):
        raise InventoryRootError(
            f"the store was built from {recorded}, not {os.path.realpath(root)}"
        )


def hash_shared(
    store: MutableMapping,
    root,
    *,
    hash_fn: Callable[[Path], str] = full_content_hash,
    checkpoint_seconds: Optional[float] = DEFAULT_CHECKPOINT_SECONDS,
) -> HashReport:
    """Hash in full the files of ``store`` that share a ``partial_id``, and keep the hash
    in their rows (``content_sha256``). Run only when asked: it reads whole files.

    A row that already has its hash is not read again, and a rescan
    (:func:`update_inventory`) keeps the hash of every file that did not change, so the
    pass is paid once per file and per change. Error rows, and files that changed since
    the scan, are skipped (``stale``).
    """
    root = as_walked(root)
    _require_same_root(store, root)
    rows = {path: _row_of(store[path]) for path in store}
    groups: "dict[str, list[InventoryRow]]" = {}
    for row in rows.values():
        if row.partial_id and row.error is None:
            groups.setdefault(row.partial_id, []).append(row)
    report = HashReport()
    checkpoint = _Checkpoint(store, checkpoint_seconds)
    for members in groups.values():
        if len(members) < 2:
            continue
        report.groups += 1
        by_sha: "dict[str, list[str]]" = {}
        for row in members:
            path = root / row.path
            try:
                stat = path.stat()
            except OSError:
                stat = None
            if stat is None or row.key != (row.path, stat.st_size, stat.st_mtime_ns):
                report.stale += (
                    1  # changed since the scan: its row, hash included, is old
                )
                continue
            if row.content_sha256 is None:
                row.content_sha256 = hash_fn(path)
                store[row.path] = row.to_dict()
                report.hashed += 1
                checkpoint.tick()  # hours of hashing
            else:
                report.cached += 1
            by_sha.setdefault(row.content_sha256, []).append(row.path)
        if len(by_sha) > 1:
            report.collisions += 1
        report.duplicates += [
            sorted(paths) for paths in by_sha.values() if len(paths) > 1
        ]
    report.duplicates.sort()
    return report


# --------------------------------------------------------------------------------------
# Promotion: a row becomes a SoundRecord
# --------------------------------------------------------------------------------------


class PromotionError(ValueError):
    """A row cannot be promoted now (it had an error, or its file changed since the scan)."""


@dataclass
class PromotedRecord(SoundRecord):
    """A :class:`~foley.base.SoundRecord` promoted from an inventory row, with the file's
    labelled cue points as ``cues`` (id, sample position, label, note): carried, not
    split into segment records, until a consumer asks for segments."""

    cues: list = field(default_factory=list)


#: ``SoundRecord.id`` prefix of a promoted file: its id is the ``sha256`` of the file's
#: bytes, which is not the PCM hash :func:`foley.index.ingest.content_id` mints on ingest.
PROMOTED_ID_PREFIX = "file-"


def promote(
    row,
    root,
    *,
    hash_fn: Callable[[Path], str] = full_content_hash,
) -> PromotedRecord:
    """The :class:`PromotedRecord` for one inventory ``row`` (a row, or its dict), under ``root``.

    Fail-closed on licence: the licence is the one the folder's sidecar asserts
    (:func:`~foley.index.license_sidecar.sidecar_license`), so no sidecar raises
    :class:`~foley.index.license_sidecar.SidecarError` and nothing is promoted. What the
    file's own metadata says about its licence is never read, so nothing widens a grant.

    The id is ``file-`` plus the ``sha256`` of the file (``row.content_sha256``, else
    hashed now), so a promoted record is keyed by real content, never by the cheap
    ``partial_id``. ``caption``, ``tags`` and the UCS CatID (``ucs_category``, as
    everywhere in foley) come from the row's ``fields``, the audio facts from its header,
    and ``uri`` is the file's path; nothing is decoded.

    Raises:
        SidecarError: No valid sidecar covers the file.
        PromotionError: The row had an error, the file changed since it was scanned, or it
            is (or sits behind) a link to a file outside ``root``.
    """
    row = _row_of(row)
    if row.error is not None:
        raise PromotionError(f"{row.path}: the scan could not read it ({row.error})")
    root = as_walked(root)
    path = root / row.path
    if not Path(os.path.realpath(path)).is_relative_to(os.path.realpath(root)):
        raise PromotionError(
            f"{row.path}: a link to a file outside {root}; its licence is not the "
            "folder's"
        )
    license_ = sidecar_license(
        path, root=root
    )  # SidecarError: no sidecar, no promotion
    try:
        stat = path.stat()
    except OSError as exc:
        raise PromotionError(f"{row.path}: {exc}") from exc
    if row.key != (row.path, stat.st_size, stat.st_mtime_ns):
        raise PromotionError(f"{row.path}: changed since it was scanned; rescan first")
    sha = row.content_sha256 or hash_fn(path)
    header, about = row.header, row.fields
    return PromotedRecord(
        id=f"{PROMOTED_ID_PREFIX}{sha}",
        uri=str(path),
        license=license_,
        caption=about.get("caption"),
        tags=list(about.get("tags", [])),
        ucs_category=about.get("ucs_catid"),
        duration_s=header.get("duration_s"),
        sample_rate=header.get("sample_rate"),
        source_sample_rate=header.get("sample_rate"),
        source_bit_depth=header.get("bits_per_sample"),
        channels=header.get("channels"),
        format=header.get("format"),
        cues=[dict(c) for c in row.cues],
    )
