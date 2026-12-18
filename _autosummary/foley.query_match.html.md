# foley.query_match

Does a search hit sound like the query? A visible `weak match` mark, never a hidden hit.

A hybrid search always returns its `k` best hits, however poor the best is. On a small
local library that is a trap: asked for “cassette tape fast-forward”, a library of four
sounds (three door creaks and a laser zap) returned all four, each with a CLAP score at
or under 0.25 and nothing to say none of them was a tape sound, and the caller concluded
no such sound existed. [`flag_weak_matches()`](#foley.query_match.flag_weak_matches) marks each hit whose text-audio cosine is
under [`TAU_CLAP`](#foley.query_match.TAU_CLAP) (`candidate.query_match == 'weak'` plus a `weak match` note),
and warns `No hit matches ...` with the next rungs of the ladder when none clears it.
Hits are never dropped or reordered: the mark is information, not a filter.

The score is the CLAP cosine the retrieval already computed (`clap_score`); a hit the
keyword ranker found alone (`clap_score is None`) is scored from its stored vector. Like
[`foley.prompt_match`](foley.prompt_match.html.md#module-foley.prompt_match), a library whose embedder does not say its text and audio
spaces are comparable (no `prompt_match_threshold`: a test’s bag-of-words fake, an
embedder that is not CLAP) gives `query_match == 'unchecked'` with the reason: never a
silent pass.

Stdlib-only import; `numpy` loads only to score an unscored hit.

### Module Attributes

| [`TAU_CLAP`](#foley.query_match.TAU_CLAP)   | The CLAP cosine under which a search hit is marked a `weak match`.                                      |
|-------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`MATCH`](#foley.query_match.MATCH)      | the hit clears [`TAU_CLAP`](#foley.query_match.TAU_CLAP), does not, or was not checked. |
| [`WEAK`](#foley.query_match.WEAK)       | the hit clears [`TAU_CLAP`](#foley.query_match.TAU_CLAP), does not, or was not checked. |
| [`UNCHECKED`](#foley.query_match.UNCHECKED)  | the hit clears [`TAU_CLAP`](#foley.query_match.TAU_CLAP), does not, or was not checked. |
| [`NEXT_RUNGS`](#foley.query_match.NEXT_RUNGS) | the rungs after `foley.search`.                                                                         |

### Functions

| [`flag_weak_matches`](#foley.query_match.flag_weak_matches)(hits, query, \*[, library, ...])   | Mark each hit under `tau_clap` as a `weak match`; return `hits` (same list, same order).   |
|-------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------|

### foley.query_match.MATCH *= 'match'*

the hit clears [`TAU_CLAP`](#foley.query_match.TAU_CLAP), does not, or was not checked.

* **Type:**
  `query_match` values

### foley.query_match.NEXT_RUNGS *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= "Next rungs: foley.add_from('freesound', query=...) (needs $FREESOUND_API_KEY) or the keyless foley.add_from('openverse', query=...) / foley.add_from('wikimedia_commons', query=...), then search again; then foley.generate(prompt, duration_s=...)."*

the rungs after `foley.search`.

* **Type:**
  What to do when the local library has no match

### foley.query_match.TAU_CLAP *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 0.35*

The CLAP cosine under which a search hit is marked a `weak match`. The same gate the
SELECT agent’s `clap` rung accepts a retrieved clip with
([`foley.agent.verify.ClapJudge`](foley.agent.verify.html.md#foley.agent.verify.ClapJudge)). Measured with `laion/larger_clap_general`
on a four-sound library (three door/wood creaks, a laser zap): every top hit for an
unrelated query (tape rewind, record scratch, whoosh, explosion, dog bark) scored
<= 0.27, while clear matches (“wood creaking”, “creaky door”) scored 0.31-0.46. The
calibrated prompt-match threshold (~0.14, [`foley.prompt_match`](foley.prompt_match.html.md#module-foley.prompt_match)) is too low here:
it was set against easy cross-prompt negatives near 0, and a retrieval’s wrong hits
are the library’s *nearest* sounds, not random ones. A false `weak` costs one
listen; a false pass sends the caller away believing the sound does not exist.

### foley.query_match.UNCHECKED *= 'unchecked'*

the hit clears [`TAU_CLAP`](#foley.query_match.TAU_CLAP), does not, or was not checked.

* **Type:**
  `query_match` values

### foley.query_match.WEAK *= 'weak'*

the hit clears [`TAU_CLAP`](#foley.query_match.TAU_CLAP), does not, or was not checked.

* **Type:**
  `query_match` values

### foley.query_match.flag_weak_matches(hits, query, `*`, library=None, embedder=None, tau_clap=0.35, warn=True, stacklevel=2)

Mark each hit under `tau_clap` as a `weak match`; return `hits` (same list, same order).

Sets `candidate.query_match` to `'match'` / `'weak'` / `'unchecked'` and, for
`weak` and `unchecked`, appends a one-line note to `candidate.notes`. Nothing
is dropped.

* **Parameters:**
  * **hits** ([`list`](https://docs.python.org/3/builtins/stdtypes.html#list)) – The [`Candidate`](foley.base.html.md#foley.base.Candidate) list a text search returned.
  * **query** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – The text the hits were searched for.
  * **library** – The library searched: its `embedder` decides whether the scores are
    comparable at all, and its `vindex` scores a keyword-only hit.
  * **embedder** – Overrides `library.embedder`.
  * **tau_clap** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – The threshold (default [`TAU_CLAP`](#foley.query_match.TAU_CLAP)).
  * **warn** ([`bool`](https://docs.python.org/3/builtins/functions.html#bool)) – Emit a `UserWarning` starting `No hit matches` when hits were checked
    and none clears `tau_clap`.
  * **stacklevel** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Passed to [`warnings.warn()`](https://docs.python.org/3/library/warnings.html#warnings.warn) (the caller’s frame by default).
* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

```pycon
>>> from foley.base import Candidate, SoundRecord
>>> hits = [Candidate(sound=SoundRecord(id="a"), clap_score=0.9)]
>>> flag_weak_matches(hits, "a door", embedder=None)[0].query_match
'unchecked'
```
