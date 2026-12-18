# foley.index.inventory

A header-only, resumable inventory of a local folder of audio files (#329).

One row per file, from container headers alone (no decode, no vectors, no licence
sidecar), so a library of tens of thousands of files is scanned in minutes and a rescan
only re-reads what changed. Compare [`foley.index.ingest.ingest_folder()`](foley.index.ingest.html.md#foley.index.ingest.ingest_folder), the heavy
pass that decodes and embeds: the inventory is the cheap first pass before it.

```pycon
>>> import tempfile, pathlib
>>> root = pathlib.Path(tempfile.mkdtemp())
>>> _ = (root / "a.txt").write_text("not audio")
>>> list(scan_folder(root))  # only audio extensions are listed
[]
```

A row carries what the headers say: the file’s identity (`path` relative to the root,
`size`, `mtime_ns`), its audio facts ([`foley.audio_headers.read_audio_header()`](foley.audio_headers.html.md#foley.audio_headers.read_audio_header)),
foley’s fields from `bext` / iXML / `LIST-INFO`
([`foley.embedded_metadata.fields_from_chunks()`](foley.embedded_metadata.html.md#foley.embedded_metadata.fields_from_chunks)), the WAV’s cue points with their
labels, and, for the other formats, the tags `mutagen` reads (ID3, Vorbis comments,
AIFF / FLAC / MP4 atoms) when it is installed (the `foley[tags]` extra).

**Resume.** `scan_folder(root, previous=rows)` yields the previous row, untouched,
for each file whose resume key (`path`, `size`, `mtime_ns`) matches, and reads
the headers of the rest. [`update_inventory()`](#foley.index.inventory.update_inventory) applies a scan to any `MutableMapping`
(a dict, a `dol` store, a [`JsonlStore`](#foley.index.inventory.JsonlStore)) and reports what it added, kept, changed
and removed.

**One open.** A file is opened once for its id, header, metadata chunks and cue points
(a RIFF’s chunks are walked once), which matters on a network drive. A custom `id_fn`
opens it again for itself, and `mutagen` opens a non-RIFF file for its tags.

**Identity.** `partial_id` is a cheap pre-key ([`partial_content_id()`](#foley.index.inventory.partial_content_id): the size plus
the first and last 64 KiB hashed). It survives renames, but two files of equal length
whose head and tail are silent can share it, so it is **not** a record id. On request,
[`hash_shared()`](#foley.index.inventory.hash_shared) reads the whole content, in chunks, of just the files that share a
`partial_id` and keeps the `sha256` in the row (so a rescan skips it). Swap the
pre-key function with `id_fn=`.

**Promotion.** [`promote()`](#foley.index.inventory.promote) turns a row into a [`PromotedRecord`](#foley.index.inventory.PromotedRecord) (a
[`SoundRecord`](foley.base.html.md#foley.base.SoundRecord) that also carries the file’s `cues`): fail-closed on
licence, which comes only from the folder’s sidecar ([`foley.index.license_sidecar`](foley.index.license_sidecar.html.md#module-foley.index.license_sidecar)),
never from what the file’s own text claims. A cue point is not a record of its own until
a consumer asks for segments.

### Module Attributes

| [`AUDIO_EXTENSIONS`](#foley.index.inventory.AUDIO_EXTENSIONS)           | Extensions listed by default (lower-case, with the dot).                                                                                                                                                   |
|-----------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`RIFF_EXTENSIONS`](#foley.index.inventory.RIFF_EXTENSIONS)            | Extensions whose chunks [`foley.embedded_metadata`](foley.embedded_metadata.html.md#module-foley.embedded_metadata) walks (RIFF WAVE).                                                         |
| [`PARTIAL_ID_WINDOW_BYTES`](#foley.index.inventory.PARTIAL_ID_WINDOW_BYTES)    | How much of each end of a file [`partial_content_id()`](#foley.index.inventory.partial_content_id) hashes.                                                                                               |
| [`CONTENT_HASH_CHUNK_BYTES`](#foley.index.inventory.CONTENT_HASH_CHUNK_BYTES)   | How many bytes [`full_content_hash()`](#foley.index.inventory.full_content_hash) reads at a time (a library file may be gigabytes).                                                                     |
| [`TAGS_EXTRA`](#foley.index.inventory.TAGS_EXTRA)                 | The extra that provides the tag reader, quoted when it is needed and absent.                                                                                                                               |
| [`TAG_NAMES`](#foley.index.inventory.TAG_NAMES)                  | Tag names (ID3 frame ids, MP4 atoms, Vorbis keys) -> one vocabulary, lower-case.                                                                                                                           |
| [`DEFAULT_CHECKPOINT_SECONDS`](#foley.index.inventory.DEFAULT_CHECKPOINT_SECONDS) | Seconds between two saves of a store that can [`save()`](#foley.index.inventory.JsonlStore.save) during a scan (time, not rows: a save rewrites the whole store, so a row count grows quadratically). |
| [`PROMOTED_ID_PREFIX`](#foley.index.inventory.PROMOTED_ID_PREFIX)         | its id is the `sha256` of the file's bytes, which is not the PCM hash [`foley.index.ingest.content_id()`](foley.index.ingest.html.md#foley.index.ingest.content_id) mints on ingest.      |

### Functions

| [`full_content_hash`](#foley.index.inventory.full_content_hash)(path, \*[, chunk_bytes])      | `sha256` of the whole file, read `chunk_bytes` at a time.                                                                       |
|--------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| [`hash_shared`](#foley.index.inventory.hash_shared)(store, root, \*[, hash_fn, ...])    | Hash in full the files of `store` that share a `partial_id`, and keep the hash in their rows (`content_sha256`).                |
| [`partial_content_id`](#foley.index.inventory.partial_content_id)(path, size, \*[, window])    | `sha1` of the size and the first and last `window` bytes: a cheap pre-key.                                                      |
| [`promote`](#foley.index.inventory.promote)(row, root, \*[, hash_fn])               | The [`PromotedRecord`](#foley.index.inventory.PromotedRecord) for one inventory `row` (a row, or its dict), under `root`. |
| [`read_row`](#foley.index.inventory.read_row)(path, \*, root[, id_fn, tags])         | The inventory row for one file (headers only).                                                                                  |
| [`read_tags`](#foley.index.inventory.read_tags)(path)                                 | The text tags `mutagen` finds in `path` as `{name: [text, ...]}` (`{}` for none).                                               |
| [`scan_folder`](#foley.index.inventory.scan_folder)(root, \*[, previous, id_fn, ...])   | Yield one [`InventoryRow`](#foley.index.inventory.InventoryRow) per audio file under `root`, headers only.              |
| [`update_inventory`](#foley.index.inventory.update_inventory)(store, root, \*[, prune, ...]) | Rescan `root` into `store` (`path -> row dict`), re-reading only what changed.                                                  |

### Classes

| [`HashReport`](#foley.index.inventory.HashReport)([groups, hashed, cached, stale, ...])   | What [`hash_shared()`](#foley.index.inventory.hash_shared) did, in counts of files.                                                                                                                                                                                         |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`InventoryReport`](#foley.index.inventory.InventoryReport)([added, kept, changed, ...])       | What [`update_inventory()`](#foley.index.inventory.update_inventory) did: counts of paths added, kept, changed, removed.                                                                                                                                                         |
| [`InventoryRow`](#foley.index.inventory.InventoryRow)(path, size, mtime_ns[, ...])          | One file of the inventory: identity, header facts and embedded text.                                                                                                                                                                                                                 |
| [`JsonlStore`](#foley.index.inventory.JsonlStore)(filepath)                               | A `path -> row dict` mapping kept in one JSON-lines file, written on `save()`.                                                                                                                                                                                                       |
| [`PromotedRecord`](#foley.index.inventory.PromotedRecord)(id[, content_sha256, ...])          | A [`SoundRecord`](foley.base.html.md#foley.base.SoundRecord) promoted from an inventory row, with the file's labelled cue points as `cues` (id, sample position, label, note): carried, not split into segment records, until a consumer asks for segments. |

### Exceptions

| [`InventoryRootError`](#foley.index.inventory.InventoryRootError)    | The store was built from another folder than the one being scanned (a wrong path, or a library that moved: `rebase_root=True` adopts the new one).   |
|------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`MissingTagReaderError`](#foley.index.inventory.MissingTagReaderError) | `mutagen` is needed to read tags and is not installed.                                                                                               |
| [`PromotionError`](#foley.index.inventory.PromotionError)        | A row cannot be promoted now (it had an error, or its file changed since the scan).                                                                  |

### foley.index.inventory.AUDIO_EXTENSIONS *= frozenset({'.aif', '.aifc', '.aiff', '.bwf', '.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav', '.wave'})*

Extensions listed by default (lower-case, with the dot).

### foley.index.inventory.CONTENT_HASH_CHUNK_BYTES *= 1048576*

How many bytes [`full_content_hash()`](#foley.index.inventory.full_content_hash) reads at a time (a library file may be gigabytes).

### foley.index.inventory.DEFAULT_CHECKPOINT_SECONDS *= 30.0*

Seconds between two saves of a store that can [`save()`](#foley.index.inventory.JsonlStore.save) during a scan
(time, not rows: a save rewrites the whole store, so a row count grows quadratically).

### *class* foley.index.inventory.HashReport(groups=0, hashed=0, cached=0, stale=0, collisions=0, duplicates=list())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`hash_shared()`](#foley.index.inventory.hash_shared) did, in counts of files.

`groups` is the number of `partial_id` values shared by two files or more;
`hashed` files were read in full now, `cached` already had their hash, and
`stale` changed since the scan (rescan, then hash). `duplicates` lists the paths of
each set of byte-identical files; `collisions` counts the `partial_id` groups whose
files differ in content (the pre-key was not enough there).

### *class* foley.index.inventory.InventoryReport(added=0, kept=0, changed=0, removed=0, unreadable=list(), pruned=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`update_inventory()`](#foley.index.inventory.update_inventory) did: counts of paths added, kept, changed, removed.

`unreadable` lists the folders that could not be read (their rows were left
alone); `pruned` is `False` when pruning was refused (see [`update_inventory()`](#foley.index.inventory.update_inventory)).

### *exception* foley.index.inventory.InventoryRootError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The store was built from another folder than the one being scanned (a wrong path,
or a library that moved: `rebase_root=True` adopts the new one).

### *class* foley.index.inventory.InventoryRow(path, size, mtime_ns, partial_id='', header=dict(), fields=dict(), cues=list(), tags=dict(), error=None, content_sha256=None, read_with=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One file of the inventory: identity, header facts and embedded text.

`key` is the resume key; `fields` are foley’s names for the descriptive text
(`caption`, `tags`, `ucs_*`, …), ready to promote to a `SoundRecord`.

#### content_sha256 *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= None*

`None` until [`hash_shared()`](#foley.index.inventory.hash_shared) (or [`promote()`](#foley.index.inventory.promote))
computes it. It lives in the row, so it is kept while the file’s resume key
matches and dropped with the row when the file changes: that is its cache.

* **Type:**
  `sha256` of the whole file

#### *classmethod* from_dict(data)

A row from [`to_dict()`](#foley.index.inventory.InventoryRow.to_dict)’s output (unknown keys are ignored).

* **Return type:**
  [`InventoryRow`](#foley.index.inventory.InventoryRow)

#### *property* key *: [tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)*

a file whose `(path, size, mtime_ns)` match is unchanged.

* **Type:**
  The resume key

#### read_with *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)*

a
rescan re-reads a row read differently from how it is asked to now.

* **Type:**
  How the row was read (the id function’s name, whether tags were read)

#### to_dict()

A JSON-ready dict ([`from_dict()`](#foley.index.inventory.InventoryRow.from_dict) is its inverse).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* foley.index.inventory.JsonlStore(filepath)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)

A `path -> row dict` mapping kept in one JSON-lines file, written on [`save()`](#foley.index.inventory.JsonlStore.save).

The smallest durable store for [`update_inventory()`](#foley.index.inventory.update_inventory); use any other
`MutableMapping` (a `dol` store over a database, say) for more. It records the
`root` it was built from (a first line `{"_inventory": {"root": ...}}`, which an
older reader would refuse as a row), and refuses a row whose `path` is not a string.
[`save()`](#foley.index.inventory.JsonlStore.save) is atomic and durable: a uniquely named temporary file in the same
folder, flushed and `fsync`-ed, then renamed over the store.

#### HEADER_KEY *= '_inventory'*

The key of the header line that holds the store’s own facts.

#### inventory_root *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= None*

The folder the rows were scanned from (set by the first [`update_inventory()`](#foley.index.inventory.update_inventory)).

#### save()

Write the header and every row, one JSON object per line, sorted by path.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### *exception* foley.index.inventory.MissingTagReaderError

Bases: [`ImportError`](https://docs.python.org/3/builtins/exceptions.html#ImportError)

`mutagen` is needed to read tags and is not installed.

### foley.index.inventory.PARTIAL_ID_WINDOW_BYTES *= 65536*

How much of each end of a file [`partial_content_id()`](#foley.index.inventory.partial_content_id) hashes.

### foley.index.inventory.PROMOTED_ID_PREFIX *= 'file-'*

its id is the `sha256` of the file’s
bytes, which is not the PCM hash [`foley.index.ingest.content_id()`](foley.index.ingest.html.md#foley.index.ingest.content_id) mints on ingest.

* **Type:**
  `SoundRecord.id` prefix of a promoted file

### *class* foley.index.inventory.PromotedRecord(id, content_sha256=None, hash_algo='sha256', uri=None, storage_mode=StorageMode.by_reference, archive_format=None, source_sample_rate=None, source_bit_depth=None, license=<factory>, caption=None, tags=list(), ucs_category=None, ucs_subcategory=None, audioset_labels=list(), duration_s=None, sample_rate=None, channels=None, loudness_lufs=None, format=None, qc=None, embedding_model=None, embedding_dim=None, embedding_ref=None, named_cue=None, schema_version=1, cues=list())

Bases: [`SoundRecord`](foley.base.html.md#foley.base.SoundRecord)

A [`SoundRecord`](foley.base.html.md#foley.base.SoundRecord) promoted from an inventory row, with the file’s
labelled cue points as `cues` (id, sample position, label, note): carried, not
split into segment records, until a consumer asks for segments.

### *exception* foley.index.inventory.PromotionError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A row cannot be promoted now (it had an error, or its file changed since the scan).

### foley.index.inventory.RIFF_EXTENSIONS *= frozenset({'.bwf', '.wav', '.wave'})*

Extensions whose chunks [`foley.embedded_metadata`](foley.embedded_metadata.html.md#module-foley.embedded_metadata) walks (RIFF WAVE).

### foley.index.inventory.TAGS_EXTRA *= 'foley[tags]'*

The extra that provides the tag reader, quoted when it is needed and absent.

### foley.index.inventory.TAG_NAMES *= {'COMM': 'comment', 'TCON': 'genre', 'TIT2': 'title', 'TKEY': 'keywords', 'desc': 'description', '©cmt': 'comment', '©gen': 'genre', '©nam': 'title'}*

Tag names (ID3 frame ids, MP4 atoms, Vorbis keys) -> one vocabulary, lower-case.

### foley.index.inventory.full_content_hash(path, `*`, chunk_bytes=1048576)

`sha256` of the whole file, read `chunk_bytes` at a time.

```pycon
>>> import tempfile, os
>>> fd, name = tempfile.mkstemp(); os.write(fd, b"abc"); os.close(fd)
3
>>> full_content_hash(name)[:8]
'ba7816bf'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### foley.index.inventory.hash_shared(store, root, \*, hash_fn=<function full_content_hash>, checkpoint_seconds=30.0)

Hash in full the files of `store` that share a `partial_id`, and keep the hash
in their rows (`content_sha256`). Run only when asked: it reads whole files.

A row that already has its hash is not read again, and a rescan
([`update_inventory()`](#foley.index.inventory.update_inventory)) keeps the hash of every file that did not change, so the
pass is paid once per file and per change. Error rows, and files that changed since
the scan, are skipped (`stale`).

* **Return type:**
  [`HashReport`](#foley.index.inventory.HashReport)

### foley.index.inventory.partial_content_id(path, size, `*`, window=65536)

`sha1` of the size and the first and last `window` bytes: a cheap pre-key.

```pycon
>>> import tempfile, os
>>> fd, name = tempfile.mkstemp(); os.write(fd, b"abc"); os.close(fd)
3
>>> partial_content_id(name, 3) == partial_content_id(name, 3)
True
```

`path` may also be an open binary file (read from its start, left open), so a reader
that has the file open anyway does not open it again.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### foley.index.inventory.promote(row, root, \*, hash_fn=<function full_content_hash>)

The [`PromotedRecord`](#foley.index.inventory.PromotedRecord) for one inventory `row` (a row, or its dict), under `root`.

Fail-closed on licence: the licence is the one the folder’s sidecar asserts
([`sidecar_license()`](foley.index.license_sidecar.html.md#foley.index.license_sidecar.sidecar_license)), so no sidecar raises
[`SidecarError`](foley.index.license_sidecar.html.md#foley.index.license_sidecar.SidecarError) and nothing is promoted. What the
file’s own metadata says about its licence is never read, so nothing widens a grant.

The id is `file-` plus the `sha256` of the file (`row.content_sha256`, else
hashed now), so a promoted record is keyed by real content, never by the cheap
`partial_id`. `caption`, `tags` and the UCS CatID (`ucs_category`, as
everywhere in foley) come from the row’s `fields`, the audio facts from its header,
and `uri` is the file’s path; nothing is decoded.

* **Raises:**
  * [**SidecarError**](foley.index.html.md#foley.index.SidecarError) – No valid sidecar covers the file.
  * [**PromotionError**](#foley.index.inventory.PromotionError) – The row had an error, the file changed since it was scanned, or it
        is (or sits behind) a link to a file outside `root`.
* **Return type:**
  [`PromotedRecord`](#foley.index.inventory.PromotedRecord)

### foley.index.inventory.read_row(path, \*, root, id_fn=<function partial_content_id>, tags=None)

The inventory row for one file (headers only). A damaged or vanished file gives
a row with `error=` set instead of raising.

* **Return type:**
  [`InventoryRow`](#foley.index.inventory.InventoryRow)

### foley.index.inventory.read_tags(path)

The text tags `mutagen` finds in `path` as `{name: [text, ...]}` (`{}` for none).

Names are one vocabulary across formats ([`TAG_NAMES`](#foley.index.inventory.TAG_NAMES): ID3 `TIT2` and
MP4 `©nam` are `title`, `COMM` / `©cmt` `comment`, …; Vorbis
comment keys are lower-cased). Pictures and other binary frames are skipped.

Raises [`MissingTagReaderError`](#foley.index.inventory.MissingTagReaderError) (an `ImportError` naming the extra) when
`mutagen` is not installed.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### foley.index.inventory.scan_folder(root, \*, previous=None, id_fn=<function partial_content_id>, extensions=frozenset({'.aif', '.aifc', '.aiff', '.bwf', '.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav', '.wave'}), tags=None, unreadable=None)

Yield one [`InventoryRow`](#foley.index.inventory.InventoryRow) per audio file under `root`, headers only.

* **Parameters:**
  * **root** – The folder to walk (recursively, in sorted order; hidden files and
    folders are skipped).
  * **previous** – Rows from an earlier scan (a mapping `path -> row` or an iterable
    of rows). A file whose resume key still matches, which was read without
    error and the way it is asked to be read now (same `id_fn`, tags on or
    off), yields its previous row untouched, with no read of the file.
  * **id_fn** ([`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path), [`int`](https://docs.python.org/3/builtins/functions.html#int)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – `id_fn(path, size) -> str` for `partial_id` (a cheap pre-key, see the
    module docs).
  * **extensions** ([`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – Extensions to list (with or without the dot, any case).
  * **tags** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – `None` reads `mutagen` tags when it is installed; `True` requires
    it ([`MissingTagReaderError`](#foley.index.inventory.MissingTagReaderError) when absent); `False` never reads tags.
  * **unreadable** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)]) – A list that receives the folders `os.walk` could not read, as
    paths relative to `root` (so a caller does not mistake them for deleted).
* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`InventoryRow`](#foley.index.inventory.InventoryRow)]

### foley.index.inventory.update_inventory(store, root, `*`, prune=True, checkpoint_seconds=30.0, rebase_root=False, \*\*scan_options)

Rescan `root` into `store` (`path -> row dict`), re-reading only what changed.

`store` is any `MutableMapping` (a dict, a `dol` store, [`JsonlStore`](#foley.index.inventory.JsonlStore)).
Files gone from disk are removed unless `prune=False`, with two safeguards: rows
under a folder the walk could not read are kept, and nothing is pruned when the scan
found no file at all while the store has rows (an unmounted or emptied root looks
like “everything was deleted”; the report says `pruned=False`). A store that
records its root ([`JsonlStore`](#foley.index.inventory.JsonlStore)) refuses another folder with
[`InventoryRootError`](#foley.index.inventory.InventoryRootError), before reading or writing anything; `rebase_root=True`
adopts the new folder (the library moved). A store with a `save` method is saved at
most every `checkpoint_seconds` (`None`: never here), so an interrupted scan keeps
its progress. `scan_options` go to [`scan_folder()`](#foley.index.inventory.scan_folder).

* **Return type:**
  [`InventoryReport`](#foley.index.inventory.InventoryReport)
