# foley.audio_headers

Audio facts from container headers alone: format, rate, channels, bit depth, length.

[`read_audio_header()`](#foley.audio_headers.read_audio_header) reads a few dozen bytes of a WAV (RIFF / RF64 / BW64), AIFF
(AIFF-C too) or FLAC file and never decodes a sample, so a library of tens of thousands
of files is read in minutes (#329). Other containers (MP3, Ogg, M4A, …) give `{}`:
their facts need a tag reader (see [`foley.index.inventory`](foley.index.inventory.html.md#module-foley.index.inventory)). Stdlib only.

```pycon
>>> import io, struct
>>> fmt = struct.pack("<HHIIHH", 1, 2, 48000, 192000, 4, 16)
>>> body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", 192000) + bytes(192000)
>>> wav = b"RIFF" + struct.pack("<I", len(body)) + body
>>> read_audio_header(wav)["duration_s"]
1.0
```

### Functions

| [`read_audio_header`](#foley.audio_headers.read_audio_header)(src, \*[, chunks])   | Format, `sample_rate`, `channels`, `bits_per_sample`, `frames`, `duration_s`.   |
|-----------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|

### foley.audio_headers.read_audio_header(src, `*`, chunks=None)

Format, `sample_rate`, `channels`, `bits_per_sample`, `frames`, `duration_s`.

`src` is a path, the file’s bytes, or an open binary file. `chunks` is the WAV’s
already walked `iter_riff_chunks` list, so a caller that walked it for other reasons
does not walk it again. WAV (RIFF / RF64 / BW64), AIFF / AIFF-C and
FLAC are read from their headers; anything else, or a file too damaged to read,
gives `{}`; `frames` and `duration_s` are `None` when the header does not
say. A missing file raises [`OSError`](https://docs.python.org/3/builtins/exceptions.html#OSError).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
