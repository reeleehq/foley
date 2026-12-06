---
name: foley-dev-add-source
description: Use when adding a new sound SOURCE to foley — either a retrieve adapter (a sound-library/API such as Freesound, BBC Sound Effects, Epidemic, Storyblocks, Pond5) or a generate adapter (a text-to-SFX model/API such as Stable Audio Open, ElevenLabs Sound Effects, AudioGen). Covers the SOURCE_CONFIG plugin pattern (mirroring arioso's per-platform config), the SourceAdapter protocol, unified query/generation vocabulary → native-param translation, lazy optional-deps, and the mandatory per-source license policy (commercial_ok / redistribute_standalone_ok / cache_bytes_ok / ai_training_ok). Triggers on adding a source, adding an adapter, wiring a new SFX API or generator into foley.
metadata:
  audience: developers
---

# Adding a source to foley

A **source** is anywhere foley gets a sound. Two main kinds, one contract (plus the
procedural kind, below):

- **retrieve** — fetch existing sounds from a library/API. Anchor: **Freesound** (CC0
  subset). Others (BBC, Epidemic, Storyblocks, Pond5, Pro Sound Effects) are mostly
  partner-gated → ship as stubs. See `misc/docs/research/01-sfx-source-apis.md`.
- **generate** — synthesize a sound (the arioso analog). Local: **Stable Audio Open**;
  hosted: **ElevenLabs Sound Effects**, and the fal endpoints (Stable Audio 3 first). See
  `misc/docs/research/02-genai-sfx-generation.md`, `13-…` and `17-genai-sfx-update-2026-10-25.md`.

The pattern mirrors [`arioso`](https://github.com/thorwhalen/arioso)'s
`arioso/platforms/<name>/` (a `config.py` declaring `PLATFORM_CONFIG` + an optional
`adapter.py`). Read an arioso platform before writing a foley source.

## Layout

```
foley/sources/<name>/
    __init__.py
    config.py     # required: declares SOURCE_CONFIG
    adapter.py    # optional: custom logic (needed for non-trivial REST / local models)
```

The source is auto-discovered by `registry.py`; third parties can also
`register_source(name, config, adapter)` at runtime.

### One package, several sources: `SOURCE_CONFIGS` (aggregators such as fal)

When one transport serves many models (fal, Replicate), each model is its own source,
because each has its own params, price and licence, but they share one adapter class.
`config.py` then declares `SOURCE_CONFIGS` (a tuple of configs) instead of, or as well as,
`SOURCE_CONFIG`; discovery registers each, and each gets its own adapter instance built
from its own config. The model: `foley/sources/fal/` (`fal_stable_audio_3`,
`fal_stable_audio_3_medium`, `fal_mirelo`, `fal_elevenlabs`, `fal_sonilo`, `fal_mmaudio`).

- **Transport through the fleet's client, not a raw SDK.** fal goes through `falaw`
  (`cached_call_fal` + `materialize_asset`) behind an injected `runner=` seam. Skip the
  client's own cache *read* (`refresh=True`): replay is foley's generations cache's job,
  and a second replay layer would make `reuse_cached=False` replay silently.
- **Build the payload with `foley.sources._dispatch.native_request`**, the function that
  keys the generations cache, then add the prompt, `native_defaults["duration_default_s"]`
  when no duration is asked (and say so in a note), and `native_defaults["fixed_arguments"]`
  (e.g. `enable_prompt_expansion=False`, so the recorded prompt is the one used; or
  `num_samples=1` where the endpoint bills per sample).
- **Read the schema, do not guess it:** `https://fal.ai/api/openapi/queue/openapi.json?endpoint_id=<id>`
  gives the native names, ranges and the output shape (`audio` as a dict or a list).
- **Record what the endpoint reports**: the seed it used (`native_defaults["seed_field"]`,
  a list for per-sample seeds), and a rewritten prompt as a note.
- **An aggregator's licence label is not the model's licence.** fal labels MMAudio
  "commercial" while its weights are CC BY-NC; fal's terms disclaim fal's own rights and
  defer to the model owner. A partner model whose terms for gateway calls are undocumented
  gets the `fal-partner-unverified` row (non-commercial) until they are confirmed.
- **Price:** `per_call` or `per_second`; a temporary intro price is recorded at the later rate, so the estimate never under-quotes. A source billed per sample says `pricing["per_sample"] = True` (`foley.cost.for_samples` scales the estimate and the actual).
- **A batch knob** (several takes per call: Mirelo's `num_samples`, diffusers' `num_waveforms_per_prompt`; #210): declare `native_defaults["batch"] = {"native_name": ..., "max": ...}`, reserve the native name from `provider_params`, and give the adapter `generate_takes(prompt, n, **affordances) -> list[GeneratedClip]` (one clip per sample, each with its own seed when the endpoint reports one, else none and a note). `foley.variations` then makes its takes in one call each batch, reserved for all of them, each take keyed `(request, index)` in the generations cache. A seed range other than the signed 32-bit one goes in `native_defaults["seed_limit"]` (one past the largest seed).
- **Tests:** a replay runner that answers only the requests it was given; a miss raises,
  never falls through to the network. One live test, behind `FOLEY_LIVE_API_TESTS=1` and the key.

### A procedural source (`kind="procedural"`)

A third kind, beside retrieve and generate (#76): synthesis from a parameter set, with no model (the sfxr family: pyfxr, jsfxr, ZzFX, rFXGen). It goes through `foley.generate` like a generator (`foley.sources.base.GENERATING_KINDS` is the SSOT for "makes a sound"), but its output is not AI: the adapter calls `generated_license(..., ai_generated=False)` under the `procedural-free` row, so it is neither watermarked nor flagged for disclosure, and its content credential says `algorithmicMedia`. The canonical affordance is `preset`, and the config's `presets` (canonical name to native function) is the SSOT of what a source plays: a new source adds presets in its config alone. With none given, `resolve_preset` picks one from the prompt with the config's `preset_keywords` (game-specific words only: "bell" or "hit" name ordinary sounds), and `plan_generation` refuses a call with neither before any work (`UnsupportedParameter`). foley's own render handling (a headroom gain, `foley.sources.base.pad_to_qc_minimum` for a blip shorter than QC admits) goes in a `render` block, not `native_defaults`. A clip a seed cannot reproduce records `generation_params["bit_exact"] = False` (so `generation_reproducible` is `False`), and a source where that can happen declares `capabilities: {"deterministic": False}` (a declared fact may narrow a derived `True`). The synthesis params stay native, reachable through `provider_params` (declare them as the policy's `known`, so a typo is refused at plan time). Record the full resolved param set, so a clip can be rebuilt from its params. The model: `foley/sources/pyfxr/`. A procedural source joins no default order: it is named.

### A generate source and the generation order

An unnamed `foley.generate` walks `foley.sources.generate.DEFAULT_GENERATE_ORDER` (today
`elevenlabs` → `fal_stable_audio_3` → `fal_elevenlabs` → `stable_audio_3` → `stable_audio`). A new generate
source is reachable by name at once; put it in the order only when it beats a neighbour on
price *and* licence, and keep a free local backend last. Paid entries are skipped unless
the operator opted in (`FOLEY_GENERATE_PAID=1`, or an order/backend named in the env):
**a key in the environment is never consent to spend** (#58). The chain skips a backend
that refuses before the call (`SourceConfigurationError`, `EgressBlocked`,
`UnsupportedParameter`) or whose call returns an `error` result; a QC, rights or budget
outcome is final. So an adapter must raise `SourceConfigurationError` for every
missing-configuration case *before* it sends anything.

- **Key env vars the fleet already uses:** if other fleet packages read the same provider
  key under another name, list it in `auth["env_var_aliases"]` (ElevenLabs:
  `ELEVEN_API_KEY`, which `an` and `voxy` read). It is then found, probed by
  `check_requirements`, and scrubbed by the test suite's paid-API guard.
- **What the provider says it charged:** when the response carries it (ElevenLabs:
  `api["credits_header"] = "character-cost"`), note it on the clip; set
  `candidate.cost_actual_usd` with `foley.cost.actual_call_cost(config, duration_s=...)`.
- **An edit source** (audio-to-audio, inpaint, extend; #162) declares `modes=["edit"]` and an `edit_op` (a `foley.base.EDIT_OPS` name) and maps the op's `EDIT_AFFORDANCES` (`audio`, `strength`, the windows) in its `param_map`. It joins no order: `foley.edit` finds it by its `edit_op`. The generation's `edit` mode (not the façade) gates the source's rights fail-closed (`derived_from=`, required: `foley.sources.edit.edit_lineage`), keys the request by that lineage, and narrows the output's licence to the source's. The model: the three `fal_stable_audio_3_*` edit sources; a second backend of an op (Mirelo's `fal_mirelo_inpaint` / `fal_mirelo_extend`, #215) is registered after the recommended one, which stays the op's default (`default_edit_backend`: the first with its key set, else the first), and is named by a refusal whose licence it fits. The schema's limits are data: a param's `min`/`max` in its `param_map` entry, and `edit_limits` (`clip_s`, `span_s`, `output_s`, each a `(lo, hi)` pair) for the source clip's, a window's and the output's lengths, all refused before any call; a nested native field is a dotted `native_name` (`segment.start_s`). A per-second edit with no `duration_s` is priced by its output's length (`foley.base.EditOp.output_seconds`; an unread clip at the longest `edit_limits` allow) and settled at the length it returned.
- A generate adapter that takes extra `**affordances` passes their names through `foley.base.reject_renamed` (or `foley.sources.base.unsupported_notes`, which does), so an old spelling such as `duration=` raises instead of being dropped.

## `SOURCE_CONFIG` (the declaration)

```python
SOURCE_CONFIG = {
    "name": "<name>",
    "kind": "retrieve",  # or "generate" / "procedural"
    "display_name": "...",
    "website": "https://...",
    "auth": {"type": "bearer_token", "env_var": "<NAME>_API_KEY"},  # or None
    # unified foley vocabulary -> this source's native names
    "param_map": {
        "query": {"native_name": "text", "required": True},  # retrieve
        "duration_s": {"native_name": "length_s"},
        # generate uses GENERATION_AFFORDANCES (prompt, duration_s, prompt_influence, ...)
    },
    "supported_affordances": ["query", "duration_s", "license"],
    "on_unsupported_param": "warn",
    # REST sources: endpoints; local models: omit and implement adapter.generate()
    "api": {
        "base_url": "https://...",
        "search_endpoint": {...},
        "download_endpoint": {...},
    },
    "output": {"default_format": "wav", "returns": "bytes"},  # or "url" / "array"
    # ⚠️ MANDATORY license policy — see invariants below
    "license": {
        "default_license_id": "CC0-1.0",  # per-item value can override
        "commercial_ok": True,
        "redistribute_standalone_ok": True,  # copyright: may the raw file be re-exposed?
        "cache_bytes_ok": False,  # TOS: may we store the bytes? (Freesound: no)
        "ai_training_ok": True,
        "requires_attribution": False,
        # Optional, only what the source's terms actually say (#77; never a grant):
        # "license_basis": "model-licence" | "vendor-tos" | "aggregator-label",
        # "license_basis_confidence": "confirmed" | "unverified",
        # "vendor_trains_on_output": True,  # the vendor reuses (trains on / sublicenses) output
        # "subscription_bound": True,       # the rights end with the subscriber plan (a subscriber library)
        # "terms_notes": ["API-level obligation, one sentence"],  # e.g. Freesound ToS §3
    },
    # The vendor's own watermark: capabilities["watermarked"] (+ "watermark_statement"),
    # kept apart from foley's AudioSeal `watermark`.
    "commercial_ok": True,  # generate guardrail (+ revenue_cap for Stable Audio Open)
    "rate": {"per_min": 60, "per_day": 2000},
    "cost": {...},
    "data_egress": "external",  # for offline/sensitive-narration mode
}
```

## The `SourceAdapter` protocol

- **retrieve:** `search(query, **affordances) -> list[Candidate]` · `get(id) -> SoundRecord`
  · `download(record) -> bytes` (honoring `cache_bytes_ok`).
- **generate:** `generate(prompt, **affordances) -> SoundRecord` (bytes/array in the blob
  store; a `LicenseRecord` marking `is_ai_generated=True`, model/seed/prompt captured).

Translate unified affordances → native params via `param_map` (like arioso's translation
layer); warn-and-drop unsupported ones per `on_unsupported_param`.

**Adherence (`prompt_influence`) is per source.** Its unified default is `None`, meaning
"the model's own default", because native scales differ widely (ElevenLabs 0..1, Stable
Audio Open CFG 1..15). A generate source that supports it declares, on
`param_map["prompt_influence"]`, a `coerce` (`{"kind": "identity"}` or
`{"kind": "linear", "lo": ..., "hi": ...}`) and a `native_default` (the model's value, or
`None` to send nothing). Map it with `foley.sources.base.native_adherence`. A distilled
checkpoint (post-trained for CFG 1) sets `native_defaults["distilled"] = True` and its
`native_default`; a requested value is then noted and not applied. A local pipeline
whose own default is not the model's must always receive an explicit value.

## License invariants (do NOT skip — foley output gets published)

1. **Every fetched or generated sound gets a `LicenseRecord`.** Seed it from
   `SOURCE_CONFIG["license"]`; let per-item API metadata override (e.g. a Freesound sound's
   actual CC license).
2. **`redistribute_standalone_ok` (copyright) is distinct from `cache_bytes_ok` (TOS).**
   Freesound CC0 → `redistribute_standalone_ok=True` but `cache_bytes_ok=False`: store
   **by-reference** (keep the source URI/id, re-fetch on use), never a permanent local copy.
   Own/generated/CC0-bulk audio → `cache_bytes_ok=True`: store **by-value** (content-hashed
   bytes in the blob store).
3. **Generate adapters carry a `commercial_ok` guardrail.** Most open SFX weights are
   CC-BY-NC → their outputs are non-commercial; mark them. Stable Audio Open is commercial
   under a **$1M revenue cap** — encode `revenue_cap_usd`.
4. **Generated audio is watermarked/disclosed** (AudioSeal + optional C2PA) — handled by
   `foley/provenance/`, but set `is_ai_generated` + generation fields on the record.
5. The agent's fail-closed `keep(record, IntendedUse)` gate depends on these flags being
   correct. Wrong flags = legal/TOS violation slips through.
6. **What the terms state, not what they grant** (#77): pass
   `terms=source_stated_terms(self.config)` to `api_license` / `generated_license`, so
   the record carries the licence basis, vendor reuse of output, API obligations
   (`terms_notes`) and the vendor watermark. A territory exclusion is a licence term:
   it goes in `LICENSE_EXCLUDED_TERRITORIES` keyed by licence id, never on the record.

## Checklist for a new source

- [ ] `foley/sources/<name>/config.py` with a complete `SOURCE_CONFIG` (incl. the full
      `license` block + `kind`).
- [ ] `adapter.py` if REST/local logic is non-trivial; else rely on the shared base adapter.
- [ ] `param_map` covers every affordance the source supports; unsupported → `warn`.
- [ ] Paging: `param_map['k']['max']` = the API's page-size cap (read by `page_size`), and
      `param_map['page']['result_window']` = the deepest result one query serves, when it
      has one (a page past it is refused before any call; its paging fields then cannot be
      set through `provider_params`).
- [ ] Generate source with `prompt_influence`: `coerce` + `native_default` declared (and
      `distilled` for a distilled checkpoint).
- [ ] License flags set correctly, especially `cache_bytes_ok` vs `redistribute_standalone_ok`.
- [ ] Optional dep in a `foley[<name>]` extra, **lazy-imported** (core stays zero-dep).
- [ ] Tests: adapter returns valid `Candidate`/`SoundRecord`s; license flags populate;
      by-reference vs by-value storage honored.
- [ ] Auto-discovered by `registry.py` (or documented `register_source` usage).

See `foley-dev-implement` for the surrounding build loop, module layout, and git flow.
