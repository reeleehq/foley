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

**Identity.** `partial_id` is a cheap pre-key ([`partial_content_id()`](#foley.index.inventory.partial_content_id): the size plus
the first and last 64 KiB hashed). It survives renames, but two files of equal length
whose head and tail are silent can share it, so it is **not** a record id: a later pass
hashes the full content of files that share a `partial_id` before one is promoted to a
[`SoundRecord`](foley.base.html.md#foley.base.SoundRecord). Swap the function with `id_fn=`.

### Module Attributes

| [`AUDIO_EXTENSIONS`](#foley.index.inventory.AUDIO_EXTENSIONS)        | Extensions listed by default (lower-case, with the dot).                                                                                           |
|--------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| [`RIFF_EXTENSIONS`](#foley.index.inventory.RIFF_EXTENSIONS)         | Extensions whose chunks [`foley.embedded_metadata`](foley.embedded_metadata.html.md#module-foley.embedded_metadata) walks (RIFF WAVE). |
| [`PARTIAL_ID_WINDOW_BYTES`](#foley.index.inventory.PARTIAL_ID_WINDOW_BYTES) | How much of each end of a file [`partial_content_id()`](#foley.index.inventory.partial_content_id) hashes.                                       |
| [`TAGS_EXTRA`](#foley.index.inventory.TAGS_EXTRA)              | The extra that provides the tag reader, quoted when it is needed and absent.                                                                       |
| [`TAG_NAMES`](#foley.index.inventory.TAG_NAMES)               | Tag names (ID3 frame ids, MP4 atoms, Vorbis keys) -> one vocabulary, lower-case.                                                                   |

### Functions

| [`partial_content_id`](#foley.index.inventory.partial_content_id)(path, size, \*[, window])   | `sha1` of the size and the first and last `window` bytes: a cheap pre-key.                                         |
|-------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|
| [`read_row`](#foley.index.inventory.read_row)(path, \*, root[, id_fn, tags])        | The inventory row for one file (headers only).                                                                     |
| [`read_tags`](#foley.index.inventory.read_tags)(path)                                | The text tags `mutagen` finds in `path` as `{name: [text, ...]}` (`{}` for none).                                  |
| [`scan_folder`](#foley.index.inventory.scan_folder)(root, \*[, previous, id_fn, ...])  | Yield one [`InventoryRow`](#foley.index.inventory.InventoryRow) per audio file under `root`, headers only. |
| [`update_inventory`](#foley.index.inventory.update_inventory)(store, root, \*[, prune])     | Rescan `root` into `store` (`path -> row dict`), re-reading only what changed.                                     |

### Classes

| [`InventoryReport`](#foley.index.inventory.InventoryReport)([added, kept, changed, ...])   | What [`update_inventory()`](#foley.index.inventory.update_inventory) did: counts of paths added, kept, changed, removed.   |
|-------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------|
| [`InventoryRow`](#foley.index.inventory.InventoryRow)(path, size, mtime_ns[, ...])      | One file of the inventory: identity, header facts and embedded text.                                                           |
| [`JsonlStore`](#foley.index.inventory.JsonlStore)(filepath)                           | A `path -> row dict` mapping kept in one JSON-lines file, written on `save()`.                                                 |

### Exceptions

| [`MissingTagReaderError`](#foley.index.inventory.MissingTagReaderError)   | `mutagen` is needed to read tags and is not installed.   |
|--------------------------------------------------------------------------|----------------------------------------------------------|

### foley.index.inventory.AUDIO_EXTENSIONS *= frozenset({'.aif', '.aifc', '.aiff', '.bwf', '.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav', '.wave'})*

Extensions listed by default (lower-case, with the dot).

### *class* foley.index.inventory.InventoryReport(added=0, kept=0, changed=0, removed=0, unreadable=list(), pruned=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`update_inventory()`](#foley.index.inventory.update_inventory) did: counts of paths added, kept, changed, removed.

`unreadable` lists the folders that could not be read (their rows were left
alone); `pruned` is `False` when pruning was refused (see [`update_inventory()`](#foley.index.inventory.update_inventory)).

### *class* foley.index.inventory.InventoryRow(path, size, mtime_ns, partial_id='', header=dict(), fields=dict(), cues=list(), tags=dict(), error=None, read_with=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One file of the inventory: identity, header facts and embedded text.

`key` is the resume key; `fields` are foley’s names for the descriptive text
(`caption`, `tags`, `ucs_*`, …), ready to promote to a `SoundRecord`.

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
`MutableMapping` (a `dol` store over a database, say) for more.

#### save()

Write every row, one JSON object per line, sorted by path.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### *exception* foley.index.inventory.MissingTagReaderError

Bases: [`ImportError`](https://docs.python.org/3/builtins/exceptions.html#ImportError)

`mutagen` is needed to read tags and is not installed.

### foley.index.inventory.PARTIAL_ID_WINDOW_BYTES *= 65536*

How much of each end of a file [`partial_content_id()`](#foley.index.inventory.partial_content_id) hashes.

### foley.index.inventory.RIFF_EXTENSIONS *= frozenset({'.bwf', '.wav', '.wave'})*

Extensions whose chunks [`foley.embedded_metadata`](foley.embedded_metadata.html.md#module-foley.embedded_metadata) walks (RIFF WAVE).

### foley.index.inventory.TAGS_EXTRA *= 'foley[tags]'*

The extra that provides the tag reader, quoted when it is needed and absent.

### foley.index.inventory.TAG_NAMES *= {'COMM': 'comment', 'TCON': 'genre', 'TIT2': 'title', 'TKEY': 'keywords', 'desc': 'description', '©cmt': 'comment', '©gen': 'genre', '©nam': 'title'}*

Tag names (ID3 frame ids, MP4 atoms, Vorbis keys) -> one vocabulary, lower-case.

### foley.index.inventory.partial_content_id(path, size, , window=65536)

`sha1` of the size and the first and last `window` bytes: a cheap pre-key.

```pycon
>>> import tempfile, os
>>> fd, name = tempfile.mkstemp(); os.write(fd, b"abc"); os.close(fd)
3
>>> partial_content_id(name, 3) == partial_content_id(name, 3)
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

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

### foley.index.inventory.update_inventory(store, root, , prune=True, \*\*scan_options)

Rescan `root` into `store` (`path -> row dict`), re-reading only what changed.

`store` is any `MutableMapping` (a dict, a `dol` store, [`JsonlStore`](#foley.index.inventory.JsonlStore)).
Files gone from disk are removed unless `prune=False`, with two safeguards: rows
under a folder the walk could not read are kept, and nothing is pruned when the
scan found no file at all while the store has rows (an unmounted or emptied root
looks like “everything was deleted”; the report says `pruned=False`).
`scan_options` go to [`scan_folder()`](#foley.index.inventory.scan_folder).

* **Return type:**
  [`InventoryReport`](#foley.index.inventory.InventoryReport)
