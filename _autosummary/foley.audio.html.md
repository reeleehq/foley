# foley.audio

Audio I/O and DSP primitives for foley.

The foundation every other foley layer decodes/encodes/transforms audio through.
It commits to a small, explicit set of representations (report 09):

> * **Working** (in RAM, between DSP ops): a `float32` NumPy array at
>   `48 kHz` — shape `(frames,)` mono or `(frames, channels)`. This is
>   the lingua franca of `soundfile`/`librosa`/`soxr` and exactly what
>   CLAP expects.
> * **Archive** (bytes at rest): **FLAC**, source sample-rate and bit-depth
>   preserved — lossless, ~40-60% smaller than WAV, self-describing.
> * **Delivery / preview** (derived): **Opus** by default (not implemented in
>   the foundation — an FFmpeg/`foley[ffmpeg]` concern surfaced later).

Design rules honoured here:

> * **Zero-dep import.** This module imports only the stdlib at top level; the
>   heavy libraries (`numpy`, `soundfile`, `soxr`, `librosa`, the
>   `mixing.loudness` meter) are lazy-imported *inside* the functions that need them, so
>   > `import foley.audio` always succeeds on a bare install and only the
>   > function you call pays for (and requires) its dependency.
> * **No magic numbers.** Every default (sample rate, dtype, archive subtype,
>   resample quality, trim/fade/loudness targets) is a named module-level
>   constant used as a keyword-only argument default.
> * **Never bundle FFmpeg / pydub / torchaudio.** MP3/AAC/Opus transcode is an
>   optional external-tool concern, not part of this royalty-free core.

All ops assume the working representation (float array, time on axis 0). `load`
is the one function that produces it from arbitrary sources (path, raw bytes, or
a file-like object).

### Module Attributes

| [`TRANSCODE_DTYPE`](#foley.audio.TRANSCODE_DTYPE)          | wide enough that PCM up to 24 bits survives a decode/encode round trip sample-exact (FLAC archive -> WAV export keeps the samples).                                             |
|---------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`AudioSource`](#foley.audio.AudioSource)              | a filesystem path, raw encoded bytes, or an already-open binary file-like object (e.g. `io.BytesIO`).                                                                           |
| [`PCM_BITS`](#foley.audio.PCM_BITS)                 | The PCM subtypes, with their bit depths (what [`is_lossless_conversion()`](#foley.audio.is_lossless_conversion) reads).                                                 |
| [`EXPORT_PCM_SUBTYPE`](#foley.audio.EXPORT_PCM_SUBTYPE)       | consumers of an export (`an`) take PCM only, and 24 bits is the archive's own depth.                                                                                            |
| [`Meter`](#foley.audio.Meter)                    | a name from `mixing.loudness.METERS` (`"numpy"`, the default; `"ffmpeg_ebur128"`; `"pyloudnorm"`) or any `(samples, sample_rate) -> integrated LUFS` callable (time on axis 0). |
| [`DEFAULT_METER`](#foley.audio.DEFAULT_METER)            | the shared component's numpy BS.1770-4 meter (foley#91), so foley needs no meter library of its own.                                                                            |
| [`ACCENT_TARGET_LUFS`](#foley.audio.ACCENT_TARGET_LUFS)       | a sound effect that punctuates, under dialogue and music.                                                                                                                       |
| [`ACCENT_START_DB`](#foley.audio.ACCENT_START_DB)          | The clip starts at the first sample within this many dB of its loudest window.                                                                                                  |
| [`ACCENT_TAIL_DB`](#foley.audio.ACCENT_TAIL_DB)           | The clip keeps its decay down to this many dB under its loudest window.                                                                                                         |
| [`ACCENT_WINDOW_S`](#foley.audio.ACCENT_WINDOW_S)          | The window the start and the tail are judged on (a transient's scale).                                                                                                          |
| [`ACCENT_FADE_IN_S`](#foley.audio.ACCENT_FADE_IN_S)         | A declick at the start, short enough to keep the transient.                                                                                                                     |
| [`ACCENT_FADE_OUT_S`](#foley.audio.ACCENT_FADE_OUT_S)        | The fade that ends the kept decay.                                                                                                                                              |
| [`ACCENT_PEAK_CEILING_DBFS`](#foley.audio.ACCENT_PEAK_CEILING_DBFS) | The sample-peak ceiling an accent is levelled under (dBFS).                                                                                                                     |

### Functions

| [`accent`](#foley.audio.accent)(samples, sample_rate, \*[, ...])           | An accent-ready clip: its transient at t=0, its decay kept, its level set.                                                         |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| [`container_of`](#foley.audio.container_of)(data)                                | The `(format, subtype)` of encoded `data`, as lowercase / libsndfile names.                                                        |
| [`duration_s`](#foley.audio.duration_s)(src)                                   | `src`'s duration in seconds, read from its header (nothing is decoded).                                                            |
| [`encode`](#foley.audio.encode)(samples, sample_rate, \*[, fmt, subtype])  | Encode `samples` fully in memory and return the container bytes.                                                                   |
| [`ensure_channels`](#foley.audio.ensure_channels)(samples, \*, channels)            | Coerce `samples` to exactly `channels` channels.                                                                                   |
| [`export_subtype`](#foley.audio.export_subtype)(fmt, src_subtype)                  | The PCM subtype an export as `fmt` uses for `src_subtype` samples.                                                                 |
| [`fade`](#foley.audio.fade)(samples, sample_rate, \*[, fade_in_s, ...])  | Apply in/out gain ramps to `samples` (a short declick by default).                                                                 |
| [`integrated_lufs`](#foley.audio.integrated_lufs)(samples, sample_rate, \*[, ...])  | Integrated loudness (LUFS, BS.1770-4) of `samples`; `-inf` when too short to gate.                                                 |
| [`is_lossless_conversion`](#foley.audio.is_lossless_conversion)(src_subtype, dst_subtype)  | Whether re-encoding `src_subtype` samples as `dst_subtype` keeps them exactly.                                                     |
| [`limit_true_peak`](#foley.audio.limit_true_peak)(samples, sample_rate, \*[, ...])  | Attenuate `samples` so their inter-sample true peak sits at or below `ceiling_dbtp`.                                               |
| [`load`](#foley.audio.load)(src, \*[, target_sr, mono, dtype])           | Decode audio into a float working array.                                                                                           |
| [`loudness_component`](#foley.audio.loudness_component)()                              | The shared loudness component, `mixing.loudness` (foley#91).                                                                       |
| [`loudness_gain_db`](#foley.audio.loudness_gain_db)(samples, sample_rate, \*, ...)   | The one loudness-gain rule: `(gain_db, measured_lufs)` to bring a clip to a target.                                                |
| [`loudness_normalize`](#foley.audio.loudness_normalize)(samples, sample_rate, \*)      | Loudness-normalize to `target_lufs`, then keep it peak-safe.                                                                       |
| [`onset_offset_s`](#foley.audio.onset_offset_s)(samples, sample_rate, \*[, ...])   | Seconds to the first sample within `within_db` of the clip's loudest window: where its transient starts (`0.0` for a silent clip). |
| [`resample`](#foley.audio.resample)(samples, sample_rate, \*[, ...])         | Resample `samples` to `target_sr` (a no-op when already there).                                                                    |
| [`resolve_meter`](#foley.audio.resolve_meter)([meter])                            | `meter`, or [`DEFAULT_METER`](#foley.audio.DEFAULT_METER) for `None`; an unknown name raises `ValueError`.        |
| [`save`](#foley.audio.save)(samples, sample_rate, dst, \*[, fmt, ...])   | Write `samples` to `dst` as `fmt`/`subtype` (default = FLAC archive).                                                              |
| [`to_mono`](#foley.audio.to_mono)(samples)                                  | Down-mix to mono by averaging channels; 1-D input passes through.                                                                  |
| [`to_working`](#foley.audio.to_working)(samples, sample_rate, \*[, mono, ...]) | Produce the canonical CLAP/QC working array from an arbitrary clip.                                                                |
| [`transcode`](#foley.audio.transcode)(data, \*, fmt[, subtype, dtype])        | Re-encode `data` as `fmt` with `subtype` (default: [`export_subtype()`](#foley.audio.export_subtype)).             |
| [`trim_silence`](#foley.audio.trim_silence)(samples, sample_rate, \*[, top_db])  | Strip leading/trailing silence, returning the clip and its kept span.                                                              |

### Classes

| [`AccentReport`](#foley.audio.AccentReport)(duration_s, lufs, lufs_padded, ...)   | What [`accent()`](#foley.audio.accent) made, measured on the clip it returns.   |
|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|

### foley.audio.ACCENT_FADE_IN_S *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 0.003*

A declick at the start, short enough to keep the transient.

### foley.audio.ACCENT_FADE_OUT_S *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 0.04*

The fade that ends the kept decay.

### foley.audio.ACCENT_PEAK_CEILING_DBFS *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= -3.0*

The sample-peak ceiling an accent is levelled under (dBFS).

### foley.audio.ACCENT_START_DB *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 35.0*

The clip starts at the first sample within this many dB of its loudest window.

### foley.audio.ACCENT_TAIL_DB *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 50.0*

The clip keeps its decay down to this many dB under its loudest window.

### foley.audio.ACCENT_TARGET_LUFS *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= -30.0*

a sound effect that punctuates, under dialogue and music.

* **Type:**
  An accent’s level

### foley.audio.ACCENT_WINDOW_S *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 0.002*

The window the start and the tail are judged on (a transient’s scale).

### *class* foley.audio.AccentReport(duration_s, lufs, lufs_padded, peak_dbfs, onset_s, trimmed_start_s, gain_db)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`accent()`](#foley.audio.accent) made, measured on the clip it returns.

`lufs` of a clip shorter than one BS.1770 block (0.4 s) is measured with the
clip padded with silence to one block (`lufs_padded`): a convention that lets
a one-shot be levelled at all, not a BS.1770 measurement. `onset_s` is where
the transient lands in the clip (`0.0` unless `pre_s` kept a lead-in);
`trimmed_start_s` is how much lead-in was cut from the source.

### foley.audio.AudioSource

a filesystem path, raw encoded bytes, or an
already-open binary file-like object (e.g. `io.BytesIO`).

* **Type:**
  A source `load` can decode

alias of [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`PathLike`](https://docs.python.org/3/library/os.html#os.PathLike) | [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes) | [`BinaryIO`](https://docs.python.org/3/library/typing.html#typing.BinaryIO)

### foley.audio.DEFAULT_METER *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'numpy'*

the shared component’s numpy
BS.1770-4 meter (foley#91), so foley needs no meter library of its own.

* **Type:**
  The meter foley measures with when none is given

### foley.audio.EXPORT_PCM_SUBTYPE *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'PCM_24'*

consumers of an export
(`an`) take PCM only, and 24 bits is the archive’s own depth.

* **Type:**
  What a non-PCM source (`FLOAT` / `DOUBLE`) is exported as

### foley.audio.Meter

a name from `mixing.loudness.METERS` (`"numpy"`, the
default; `"ffmpeg_ebur128"`; `"pyloudnorm"`) or any
`(samples, sample_rate) -> integrated LUFS` callable (time on axis 0).

* **Type:**
  A loudness meter

alias of [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | `Callable`[[`ndarray`, [`int`](https://docs.python.org/3/builtins/functions.html#int)], [`float`](https://docs.python.org/3/builtins/functions.html#float)]

### foley.audio.PCM_BITS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [int](https://docs.python.org/3/builtins/functions.html#int)]* *= {'PCM_16': 16, 'PCM_24': 24, 'PCM_32': 32, 'PCM_S8': 8, 'PCM_U8': 8}*

The PCM subtypes, with their bit depths (what [`is_lossless_conversion()`](#foley.audio.is_lossless_conversion) reads).

### foley.audio.TRANSCODE_DTYPE *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'float64'*

wide enough that PCM up to 24 bits survives a
decode/encode round trip sample-exact (FLAC archive -> WAV export keeps the samples).

* **Type:**
  The decode dtype of [`transcode()`](#foley.audio.transcode)

### foley.audio.accent(samples, sample_rate, `*`, target_lufs=-30.0, start_db=35.0, tail_db=50.0, window_s=0.002, pre_s=0.0, fade_in_s=0.003, fade_out_s=0.04, max_len_s=None, peak_ceiling_dbfs=-3.0, min_block_s=0.4, meter=None)

An accent-ready clip: its transient at t=0, its decay kept, its level set.

A late transient makes a sound feel late on its cue, a trim that cuts the decay
makes it clipped, and a one-shot shorter than one BS.1770 block is left unlevelled
by [`loudness_normalize()`](#foley.audio.loudness_normalize). In order:

1. **start**: the first sample within `start_db` of the loudest `window_s`
   window ([`onset_offset_s()`](#foley.audio.onset_offset_s)), keeping `pre_s` before it;
2. **tail**: up to the last window within `tail_db` of the loudest, so the decay
   stays; then at most `max_len_s`;
3. **fades**: `fade_in_s` (a declick) and `fade_out_s`;
4. **level**: to `target_lufs` by [`loudness_gain_db()`](#foley.audio.loudness_gain_db) (silent and near-silent
   clips are not amplified; the sample peak stays under `peak_ceiling_dbfs`); a
   clip shorter than `min_block_s` is measured padded with silence to one block,
   and the report says so (`lufs_padded`).

* **Parameters:**
  * **samples** (`ndarray`) – Working array (mono or multichannel, time on axis 0).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz.
* **Returns:**
  the clip in `samples`’ dtype, and an [`AccentReport`](#foley.audio.AccentReport)
  measured on it. A silent clip comes back unchanged with `gain_db` 0.
* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[`ndarray`, [`AccentReport`](#foley.audio.AccentReport)]

Lazy dependencies: `numpy`, `mixing.loudness` (the meter).

### foley.audio.container_of(data)

The `(format, subtype)` of encoded `data`, as lowercase / libsndfile names.

Lazy dependency: `soundfile`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### foley.audio.duration_s(src)

`src`’s duration in seconds, read from its header (nothing is decoded).

`src` is a path or raw encoded `bytes` (a file-like object would be left
moved, so decode it with [`load()`](#foley.audio.load) instead).

Lazy dependency: `soundfile`.

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.audio.encode(samples, sample_rate, `*`, fmt='flac', subtype='PCM_24')

Encode `samples` fully in memory and return the container bytes.

This is the producer for the content-addressed byte store: default output is
the FLAC archive form.

* **Parameters:**
  * **samples** (`ndarray`) – The working array to encode.
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz.
  * **fmt** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Container/codec name (case-insensitive).
  * **subtype** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Sample subtype (e.g. `PCM_24`).
* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)
* **Returns:**
  The encoded audio as `bytes`.

Lazy dependency: `soundfile`.

### foley.audio.ensure_channels(samples, `*`, channels)

Coerce `samples` to exactly `channels` channels.

Mappings: mono -> N by duplication; N -> mono by mean; N -> M (N != M, both
> 1) by collapsing to mono then tiling up to M.

* **Parameters:**
  * **samples** (`ndarray`) – Mono or multichannel working array.
  * **channels** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Target channel count (must be >= 1).
* **Return type:**
  `ndarray`
* **Returns:**
  A `(frames,)` array when `channels == 1`, else a
  `(frames, channels)` array.
* **Raises:**
  [**ValueError**](https://docs.python.org/3/builtins/exceptions.html#ValueError) – If `channels < 1`.

Lazy dependency: `numpy` (only for the up-mix / tile path).

### foley.audio.export_subtype(fmt, src_subtype)

The PCM subtype an export as `fmt` uses for `src_subtype` samples.

The source’s own when it is PCM and `fmt` holds it, else
[`EXPORT_PCM_SUBTYPE`](#foley.audio.EXPORT_PCM_SUBTYPE) when `fmt` holds that, else `fmt`’s default.

Lazy dependency: `soundfile`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### foley.audio.fade(samples, sample_rate, `*`, fade_in_s=0.01, fade_out_s=0.01, kind='linear')

Apply in/out gain ramps to `samples` (a short declick by default).

Ramp lengths are clamped to at most `len(samples) // 2` so the in- and
out-ramps never overlap on tiny inputs.

* **Parameters:**
  * **samples** (`ndarray`) – Working array (mono or multichannel).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz (converts the fade durations to samples).
  * **fade_in_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Fade-in duration in seconds.
  * **fade_out_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Fade-out duration in seconds.
  * **kind** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – `'linear'` or `'equal_power'` ramp shape.
* **Return type:**
  `ndarray`
* **Returns:**
  A new array with the fade envelope applied (input is not mutated).

Lazy dependency: `numpy`.

### foley.audio.integrated_lufs(samples, sample_rate, `*`, min_block_s=0.4, meter=None)

Integrated loudness (LUFS, BS.1770-4) of `samples`; `-inf` when too short to gate.

The one measurer [`loudness_gain_db()`](#foley.audio.loudness_gain_db) and the WEAVE master share. The length
guard uses `math.ceil` (not `int(round)`) to mirror pyloudnorm’s float threshold
`n < block_size*rate` at every sample rate, including rates where `0.4*sr` is
not integral; identical to `int(round)` at all standard (÷5) rates.

`meter` (default [`DEFAULT_METER`](#foley.audio.DEFAULT_METER)) picks the BS.1770 implementation (see
[`Meter`](#foley.audio.Meter)); the too-short guard stays here, outside the meter, so every meter
sees the same clips.

Lazy dependency: `mixing.loudness` (see [`loudness_component()`](#foley.audio.loudness_component)).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.audio.is_lossless_conversion(src_subtype, dst_subtype)

Whether re-encoding `src_subtype` samples as `dst_subtype` keeps them exactly.

```pycon
>>> is_lossless_conversion("PCM_16", "PCM_24"), is_lossless_conversion("FLOAT", "PCM_24")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### foley.audio.limit_true_peak(samples, sample_rate, `*`, ceiling_dbtp=-1.0, oversample=None)

Attenuate `samples` so their inter-sample true peak sits at or below `ceiling_dbtp`.

A **static** gain — the whole clip is turned down by one factor, never boosted —
which is transparent and exactly what a Tier-0 range fault needs: after it, a
flat-topped run or an over-ceiling peak is no longer at full scale. It is not a
dynamic look-ahead limiter (that is `mixing.loudness.limit_peaks()`, the WEAVE
master’s default), so the distortion
of a heavily clipped clip stays in the waveform; that is why [`foley.repair`](foley.repair.html.md#module-foley.repair)
applies it only to a clip just over the clipping gate.

* **Parameters:**
  * **samples** (`ndarray`) – Working array (mono or multichannel).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz (passed to the true-peak measurement).
  * **ceiling_dbtp** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – The true-peak ceiling in dBTP (default: foley’s -1 dBTP).
  * **oversample** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]) – Oversampling factor for the true-peak estimate (default: the
    QC table’s `true_peak_oversample`, `None`: mixing’s own).
* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[`ndarray`, [`float`](https://docs.python.org/3/builtins/functions.html#float)]
* **Returns:**
  `(attenuated, gain_db)`. `gain_db` is `0.0` — and `samples` comes back
  as is — when the clip is already under the ceiling or is silent.

Lazy dependency: `mixing[loudness]` (via [`foley.qc.true_peak_dbtp()`](foley.qc.html.md#foley.qc.true_peak_dbtp)).

### foley.audio.load(src, `*`, target_sr=None, mono=False, dtype='float32')

Decode audio into a float working array.

`src` may be a filesystem path, raw encoded `bytes` (wrapped in a
`BytesIO` so nothing touches disk), or any binary file-like object.

* **Parameters:**
  * **src** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`PathLike`](https://docs.python.org/3/library/os.html#os.PathLike), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`BinaryIO`](https://docs.python.org/3/library/typing.html#typing.BinaryIO)]) – Path, raw bytes, or file-like object to decode.
  * **target_sr** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]) – If given, resample the decoded audio to this rate (via
    [`resample()`](#foley.audio.resample)); otherwise the native rate is returned.
  * **mono** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – If `True`, down-mix multichannel audio to mono.
  * **dtype** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – NumPy dtype string for the returned array (default `float32`).
* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[`ndarray`, [`int`](https://docs.python.org/3/builtins/functions.html#int)]
* **Returns:**
  A `(samples, sample_rate)` tuple. `samples` has shape `(frames,)`
  (mono) or `(frames, channels)`; `sample_rate` reflects any resample.

Lazy dependencies: `soundfile` (and `soxr` when `target_sr` differs).

### foley.audio.loudness_component()

The shared loudness component, `mixing.loudness` (foley#91).

Raises `ImportError` naming the install line when it, or the scipy its
meter and limiter filter with, is missing.

### foley.audio.loudness_gain_db(samples, sample_rate, `*`, target_lufs, peak_ceiling_dbfs=-1.0, short_peak_dbfs=None, max_boost_db=None, min_block_s=0.4, gate_floor_lufs=-70.0, silent_peak_dbfs=-80.0, meter=None)

The one loudness-gain rule: `(gain_db, measured_lufs)` to bring a clip to a target.

The policy for short, near-silent and high-crest clips lives here, and
[`loudness_normalize()`](#foley.audio.loudness_normalize) and [`foley.level.reference_gain_db()`](foley.level.html.md#foley.level.reference_gain_db) both apply it:

* a silent (peak at or under `silent_peak_dbfs`) or non-finite clip: `0.0`;
* integrated loudness (BS.1770-4, gated) at or under `gate_floor_lufs`:
  near-silent, `0.0` (flag, don’t amplify);
* a clip shorter than one gating block (`min_block_s`) cannot be measured
  (`measured = -inf`): with `short_peak_dbfs` it is levelled by its sample peak
  to that level, without it `0.0`;
* otherwise `target_lufs - measured`;

and a non-zero gain is capped so the sample peak stays at or under
`peak_ceiling_dbfs` (a high-crest clip is held back) and, when `max_boost_db` is
given, the boost at that many dB. `meter` swaps the loudness measurer (see
[`Meter`](#foley.audio.Meter)). Pure and deterministic.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`float`](https://docs.python.org/3/builtins/functions.html#float), [`float`](https://docs.python.org/3/builtins/functions.html#float)]
* **Returns:**
  `(gain_db, measured_lufs)`; `measured_lufs` is `-inf` for a clip too short
  to measure, a value at or under `LUFS_GATE_FLOOR` for a near-silent one.

Lazy dependencies: `mixing.loudness` (+ `numpy`).

### foley.audio.loudness_normalize(samples, sample_rate, `*`, target_lufs=-16.0, peak_ceiling_dbfs=-1.0, min_block_s=0.4, meter=None)

Loudness-normalize to `target_lufs`, then keep it peak-safe.

Integrated loudness is measured (ITU-R BS.1770-4 / EBU R128), the signal is
scaled to `target_lufs`, and finally attenuated so its sample peak sits at
or below `peak_ceiling_dbfs`: the gain is [`loudness_gain_db()`](#foley.audio.loudness_gain_db). Inputs are
returned **unchanged** (flag them, don’t amplify) when silent or non-finite,
near-silent (measured loudness at or below `LUFS_GATE_FLOOR`), or shorter than one
BS.1770 gating block (`min_block_s`) — which a gated meter cannot measure
(routine for one-shots: clicks, blips, gunshots).

* **Parameters:**
  * **samples** (`ndarray`) – Working array (mono or multichannel, time on axis 0).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz.
  * **target_lufs** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Desired integrated loudness (default = foley’s podcast
    target).
  * **peak_ceiling_dbfs** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Sample-peak ceiling (dBFS) applied after loudness
    normalization. Note this is a *sample*-peak limit, not an inter-sample
    true-peak (dBTP) limit — see [`foley.qc.true_peak_dbtp()`](foley.qc.html.md#foley.qc.true_peak_dbtp) for the
    oversampled measurement.
  * **min_block_s** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – Minimum clip length (seconds) that can be loudness-measured;
    shorter clips are returned unchanged with `measured = -inf`.
  * **meter** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[`ndarray`, [`int`](https://docs.python.org/3/builtins/functions.html#int)], [`float`](https://docs.python.org/3/builtins/functions.html#float)], [`None`](https://docs.python.org/3/builtins/constants.html#None)]) – A [`Meter`](#foley.audio.Meter) (default [`DEFAULT_METER`](#foley.audio.DEFAULT_METER)).
* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[`ndarray`, [`float`](https://docs.python.org/3/builtins/functions.html#float)]
* **Returns:**
  `(normalized, measured_input_lufs)`. When the input is near-silent or
  too short to measure, `normalized` is the unchanged input and
  `measured_input_lufs` is at or below `LUFS_GATE_FLOOR` (`-inf` for
  the too-short case).

Lazy dependencies: `mixing.loudness` (+ `numpy`).

### foley.audio.onset_offset_s(samples, sample_rate, `*`, within_db=35.0, window_s=0.002)

Seconds to the first sample within `within_db` of the clip’s loudest window:
where its transient starts (`0.0` for a silent clip).

Sample-exact, unlike a hop-based trim (librosa’s starts up to a hop early).

```pycon
>>> import numpy as np
>>> x = np.zeros(1000); x[250:] = 0.5
>>> onset_offset_s(x, 1000)
0.25
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.audio.resample(samples, sample_rate, `*`, target_sr=48000, quality='HQ')

Resample `samples` to `target_sr` (a no-op when already there).

* **Parameters:**
  * **samples** (`ndarray`) – Working array (mono `(frames,)` or `(frames, channels)`).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The array’s current rate in Hz.
  * **target_sr** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Desired output rate in Hz (default = the working rate).
  * **quality** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – soxr quality preset (`QQ`/`LQ`/`MQ`/`HQ`/`VHQ`).
* **Return type:**
  `ndarray`
* **Returns:**
  The resampled array (the input unchanged when `sample_rate ==
  target_sr`). dtype is preserved by soxr.

Lazy dependency: `soxr`.

### foley.audio.resolve_meter(meter=None)

`meter`, or [`DEFAULT_METER`](#foley.audio.DEFAULT_METER) for `None`; an unknown name raises `ValueError`.

Callers that read a meter error as “not measurable” resolve first, so a typo is
never mistaken for an unreadable clip. A name is checked only when the component
is installed (measuring reports a missing one).

* **Return type:**
  [`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[`ndarray`, [`int`](https://docs.python.org/3/builtins/functions.html#int)], [`float`](https://docs.python.org/3/builtins/functions.html#float)]]

### foley.audio.save(samples, sample_rate, dst, `*`, fmt='flac', subtype='PCM_24')

Write `samples` to `dst` as `fmt`/`subtype` (default = FLAC archive).

* **Parameters:**
  * **samples** (`ndarray`) – The working array to write (shape `(frames,)` or
    `(frames, channels)`).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz.
  * **dst** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`PathLike`](https://docs.python.org/3/library/os.html#os.PathLike), [`BinaryIO`](https://docs.python.org/3/library/typing.html#typing.BinaryIO)]) – Destination path or writable binary file-like object.
  * **fmt** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Container/codec name (case-insensitive; passed to libsndfile).
  * **subtype** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Sample subtype (e.g. `PCM_24`, `PCM_16`, `FLOAT`).
* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

Lazy dependency: `soundfile`.

### foley.audio.to_mono(samples)

Down-mix to mono by averaging channels; 1-D input passes through.

* **Parameters:**
  **samples** (`ndarray`) – Mono `(frames,)` or multichannel `(frames, channels)` array.
* **Return type:**
  `ndarray`
* **Returns:**
  A 1-D mono array (dtype preserved).

### foley.audio.to_working(samples, sample_rate, `*`, mono=True, target_sr=48000, dtype='float32')

Produce the canonical CLAP/QC working array from an arbitrary clip.

Down-mixes (when `mono`), resamples to `target_sr`, and casts to
`dtype` — the `float32` @ 48 kHz mono array every embedder/tagger/QC
check consumes.

* **Parameters:**
  * **samples** (`ndarray`) – Decoded working array (mono or multichannel).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The array’s current rate in Hz.
  * **mono** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – If `True`, down-mix to mono.
  * **target_sr** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Working sample rate in Hz.
  * **dtype** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Output NumPy dtype string.
* **Return type:**
  `ndarray`
* **Returns:**
  The canonical working array.

Lazy dependency: `soxr` (only when `sample_rate != target_sr`).

### foley.audio.transcode(data, `*`, fmt, subtype=None, dtype='float64')

Re-encode `data` as `fmt` with `subtype` (default: [`export_subtype()`](#foley.audio.export_subtype)).

`data` already in `fmt` and that subtype comes back unchanged, byte for byte.
Otherwise it is decoded at `dtype` and encoded: a FLAC `PCM_24` archive gives a
sample-exact `PCM_24` WAV; a `FLOAT` source gives `PCM_24` (quantised: see
[`is_lossless_conversion()`](#foley.audio.is_lossless_conversion)).

Lazy dependency: `soundfile`.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

### foley.audio.trim_silence(samples, sample_rate, `*`, top_db=30.0)

Strip leading/trailing silence, returning the clip and its kept span.

Silence detection runs on a transient mono down-mix (so librosa’s time-last
convention never clashes with foley’s time-first `(frames, channels)`
layout); the returned sample indices then slice the *original* array along
axis 0, preserving its channel layout.

* **Parameters:**
  * **samples** (`ndarray`) – Working array (mono or multichannel).
  * **sample_rate** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Sample rate in Hz (kept in the signature for API symmetry;
    trimming is index-based).
  * **top_db** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – A frame is silent when it sits at least this many dB below the
    reference (peak) level.
* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[`ndarray`, [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]
* **Returns:**
  `(trimmed, (start_sample, end_sample))`. On all-silent (or otherwise
  degenerate) input the original array is returned unchanged with a
  full-length span `(0, len(samples))`.

Lazy dependency: `librosa`.
