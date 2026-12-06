"""Audio facts from container headers alone: format, rate, channels, bit depth, length.

:func:`read_audio_header` reads a few dozen bytes of a WAV (RIFF / RF64 / BW64), AIFF
(AIFF-C too) or FLAC file and never decodes a sample, so a library of tens of thousands
of files is read in minutes (#329). Other containers (MP3, Ogg, M4A, ...) give ``{}``:
their facts need a tag reader (see :mod:`foley.index.inventory`). Stdlib only.

>>> import io, struct
>>> fmt = struct.pack("<HHIIHH", 1, 2, 48000, 192000, 4, 16)
>>> body = b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", 192000) + bytes(192000)
>>> wav = b"RIFF" + struct.pack("<I", len(body)) + body
>>> read_audio_header(wav)["duration_s"]
1.0
"""

from __future__ import annotations

import contextlib
import io
import math
import struct
from typing import Any, BinaryIO

from .embedded_metadata import iter_riff_chunks

#: Bytes of a FLAC ``STREAMINFO`` block that carry the rate, channels, depth and length.
_FLAC_STREAMINFO_BYTES = 34
#: Offset, inside ``STREAMINFO``, of the packed 64 bits (rate:20 ch:3 bps:5 samples:36).
_FLAC_PACKED_AT = 10


def _open(src):
    """A context manager over a binary file for ``src``: a path (opened, then closed), the
    file's bytes, or an open binary file object (used as it is, left open for its owner)."""
    if isinstance(src, (bytes, bytearray, memoryview)):
        return io.BytesIO(src)
    if hasattr(src, "read"):
        return contextlib.nullcontext(src)
    return open(src, "rb")


def _facts(fmt: str, rate: int, channels: int, bits: int, frames) -> dict:
    """The common header dict; ``frames`` and ``duration_s`` are ``None`` when the
    header does not say (a truncated file, a FLAC streamed without a length)."""
    return {
        "format": fmt,
        "sample_rate": rate,
        "channels": channels,
        "bits_per_sample": bits,
        "frames": frames,
        "duration_s": frames / rate if rate and frames is not None else None,
    }


def _read_wav(f: BinaryIO, chunks=None) -> dict:
    fmt, data_size = None, None
    for chunk_id, offset, size in iter_riff_chunks(f) if chunks is None else chunks:
        if chunk_id == b"fmt " and size >= 16 and fmt is None:
            f.seek(offset)
            fmt = struct.unpack("<HHIIHH", f.read(16))
        elif chunk_id == b"data" and data_size is None:
            data_size = size
        if fmt and data_size is not None:
            break
    if fmt is None:
        return {}
    _tag, channels, rate, _byte_rate, align, bits = fmt
    frames = data_size // align if data_size is not None and align else None
    return _facts("wav", rate, channels, bits, frames)


def _extended_to_float(raw: bytes) -> float:
    """An 80-bit IEEE extended float (AIFF's sample rate) as a Python float."""
    (exponent, mantissa) = struct.unpack(">HQ", raw)
    sign = -1.0 if exponent & 0x8000 else 1.0
    exponent &= 0x7FFF
    if exponent == 0 and mantissa == 0:
        return 0.0
    return sign * mantissa * math.ldexp(1.0, exponent - 16383 - 63)


def _read_aiff(f: BinaryIO) -> dict:
    total = f.seek(0, 2)
    pos = 12
    while pos + 8 <= total:
        f.seek(pos)
        chunk_id, size = struct.unpack(">4sI", f.read(8))
        if chunk_id == b"COMM" and size >= 18:
            raw = f.read(18)
            if len(raw) < 18:
                return {}
            channels, frames, bits, rate = struct.unpack(">HIH10s", raw)
            return _facts(
                "aiff", int(round(_extended_to_float(rate))), channels, bits, frames
            )
        pos += 8 + size + (size & 1)
    return {}


def _flac_start(f: BinaryIO) -> int:
    """Where ``fLaC`` starts: 0, or after a leading ID3v2 tag (a common wrapper)."""
    f.seek(0)
    head = f.read(10)
    if head[:3] != b"ID3" or len(head) < 10:
        return 0
    size = 0
    for byte in head[6:10]:  # a 28-bit "synchsafe" integer
        size = (size << 7) | (byte & 0x7F)
    return 10 + size


def _read_flac(f: BinaryIO) -> dict:
    start = _flac_start(f)
    f.seek(start)
    if f.read(4) != b"fLaC":  # an ID3-tagged MP3, say
        return {}
    header = f.read(4)
    if len(header) < 4 or header[0] & 0x7F != 0:  # first block must be STREAMINFO
        return {}
    block = f.read(_FLAC_STREAMINFO_BYTES)
    if len(block) < _FLAC_STREAMINFO_BYTES:
        return {}
    (packed,) = struct.unpack(">Q", block[_FLAC_PACKED_AT : _FLAC_PACKED_AT + 8])
    rate = packed >> 44
    channels = ((packed >> 41) & 0x7) + 1
    bits = ((packed >> 36) & 0x1F) + 1
    frames = packed & ((1 << 36) - 1) or None  # 0 = unknown (a stream)
    return _facts("flac", rate, channels, bits, frames)


def read_audio_header(src, *, chunks=None) -> "dict[str, Any]":
    """Format, ``sample_rate``, ``channels``, ``bits_per_sample``, ``frames``, ``duration_s``.

    ``src`` is a path, the file's bytes, or an open binary file. ``chunks`` is the WAV's
    already walked ``iter_riff_chunks`` list, so a caller that walked it for other reasons
    does not walk it again. WAV (RIFF / RF64 / BW64), AIFF / AIFF-C and
    FLAC are read from their headers; anything else, or a file too damaged to read,
    gives ``{}``; ``frames`` and ``duration_s`` are ``None`` when the header does not
    say. A missing file raises :class:`OSError`.
    """
    with _open(src) as f:
        f.seek(0)  # an open file is read from its start, wherever its owner left it
        head = f.read(12)
        f.seek(0)
        try:
            if head[:4] in (b"RIFF", b"RF64", b"BW64") and head[8:12] == b"WAVE":
                return _read_wav(f, chunks)
            if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
                return _read_aiff(f)
            if head[:4] == b"fLaC" or head[:3] == b"ID3":
                return _read_flac(f)
        except (struct.error, OverflowError, ValueError):  # a damaged header
            return {}
    return {}
