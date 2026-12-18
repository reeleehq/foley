# foley.eval

Tier-1 retrieval evaluation — metrics, a frozen golden set, and the nDCG gate.

This subpackage answers “did we retrieve the right sound?” with TREC-style
ranking metrics (`nDCG@10` / `Recall@k` / `mAP@10` / `MRR@10`) over a
frozen golden set, and ships the **PR gate**: a pytest check that blocks a change
whose `nDCG@10` regresses by more than `0.02` on the Ring-0 golden set. Every
part is pure numpy/stdlib and deterministic — no `ranx`/`numba`, no CLAP, no
downloads — so the gate runs on every index/embedder/prompt PR in foley’s CI.

Tier-2 fit-judging (#10b) — “does this clip match the intent?” — lives alongside
in [`fit`](foley.eval.fit.html.md#module-foley.eval.fit) (the judge-based fit harness), [`reliability`](foley.eval.reliability.html.md#module-foley.eval.reliability)
(Krippendorff’s α + judge-vs-human calibration), [`fidelity`](foley.eval.fidelity.html.md#module-foley.eval.fidelity)
(set-level FAD/KAD generation fidelity) and [`aesthetics`](foley.eval.aesthetics.html.md#module-foley.eval.aesthetics) (per-clip
Audiobox Aesthetics scores). Tier-2 is nightly/pre-release + cost-gated —
NOT a per-PR gate — and never touches the retrieval ranking. The tasteful-weave eval (#45),
[`taste`](foley.eval.taste.html.md#module-foley.eval.taste), reports the restraint / licence / placement / loudness of a whole
sound design over a passage set, with a pluggable `designer` (`foley.score` by
default). All numpy imports are function-local so `import foley` stays dol-only.

### Functions

| [`ndcg_at_k`](#foley.eval.ndcg_at_k)(qrels_q, run_q[, k])                     | Normalized DCG at `k` with linear gains (0.0 when no graded answer).                                                                                     |
|-----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`recall_at_k`](#foley.eval.recall_at_k)(qrels_q, run_q[, k, rel_lvl])          | Fraction of ALL relevant docs (grade ≥ `rel_lvl`) retrieved in the top-`k`.                                                                              |
| [`precision_at_k`](#foley.eval.precision_at_k)(qrels_q, run_q[, k, rel_lvl])       | Fraction of the top-`k` that is relevant (denominator is literal `k`).                                                                                   |
| [`average_precision_at_k`](#foley.eval.average_precision_at_k)(qrels_q, run_q[, k, ...])   | Average precision (trec_eval `map`: divide by TOTAL relevant, not `min(R,k)`).                                                                           |
| [`mrr_at_k`](#foley.eval.mrr_at_k)(qrels_q, run_q[, k, rel_lvl])             | Reciprocal rank of the first relevant doc in the top-`k` (0.0 if none).                                                                                  |
| [`mean_over_queries`](#foley.eval.mean_over_queries)(values)                          | Macro-average of per-query metric values (0.0 for an empty list).                                                                                        |
| [`build_run`](#foley.eval.build_run)(candidates)                              | Turn an ordered `search()` result into a run row with distinct scores.                                                                                   |
| [`evaluate_run`](#foley.eval.evaluate_run)(run, qrels, \*[, k, metrics, ...])    | Score a `run` against `qrels`, returning a [`RetrievalReport`](#foley.eval.RetrievalReport).                                             |
| [`load_golden`](#foley.eval.load_golden)([path])                                | Load and validate the frozen golden set from `path` (JSON list).                                                                                         |
| [`to_qrels`](#foley.eval.to_qrels)(golden)                                   | Flatten the golden set into TREC qrels: `{query_id: {clip_id: grade}}`.                                                                                  |
| [`build_eval_library`](#foley.eval.build_eval_library)(\*[, embedder, manifest_path])  | Build the ephemeral Ring-0 eval library (stem ids + injected caption vectors).                                                                           |
| [`run_ring0_retrieval_eval`](#foley.eval.run_ring0_retrieval_eval)(\*[, k, ...])             | Score the golden set's queries against the Ring-0 library — the gate input.                                                                              |
| [`load_baseline`](#foley.eval.load_baseline)([path])                              | Load the committed baseline dict from `path`.                                                                                                            |
| [`write_baseline`](#foley.eval.write_baseline)(report, \*[, path, metric, ...])    | Write a fresh baseline from `report` (the `--update-baseline` action).                                                                                   |
| [`is_stale`](#foley.eval.is_stale)(baseline, \*, seed_path, manifest_path)   | True if the baseline's fixture stamps no longer match the fixtures on disk.                                                                              |
| [`write_fit_baseline`](#foley.eval.write_fit_baseline)(report, \*[, path, level, ...]) | Write a fresh Tier-2 fit baseline from a [`FitReport`](foley.eval.fit.html.md#foley.eval.fit.FitReport).                            |
| [`check_fit_baseline`](#foley.eval.check_fit_baseline)(report, baseline, \*[, ...])    | Gate `report` against a committed fit baseline: `(passed, message)`.                                                                                     |
| [`run_fit_eval`](#foley.eval.run_fit_eval)(\*[, golden, golden_path, ...])       | Run the Tier-2 fit eval over a stratified golden sample → a [`FitReport`](#foley.eval.FitReport).                                  |
| [`fit_precision`](#foley.eval.fit_precision)(matches, relevants)                  | Fraction of judge-accepted candidates that are actually gold-relevant.                                                                                   |
| [`fit_recall`](#foley.eval.fit_recall)(matches, relevants)                     | `TP / (TP + FN)` — of the gold-relevant candidates, how many the judge confirmed.                                                                        |
| [`fit_f1`](#foley.eval.fit_f1)(matches, relevants)                         | The harmonic mean of [`fit_precision()`](#foley.eval.fit_precision) and [`fit_recall()`](#foley.eval.fit_recall). |
| [`stratified_sample`](#foley.eval.stratified_sample)(units, \*, strata_keys, ...)     | Deterministic seeded stratified draw over `units` — the cost gate.                                                                                       |
| [`krippendorff_alpha`](#foley.eval.krippendorff_alpha)(reliability_data, \*[, ...])    | Krippendorff's α over `(raters × units)` ratings (`nan` = missing).                                                                                      |
| [`percent_agreement`](#foley.eval.percent_agreement)(reliability_data)                | Raw pairwise percent agreement, reported ALONGSIDE α (report 08 §2.3).                                                                                   |
| [`reliability_band`](#foley.eval.reliability_band)(alpha)                            | Map an α (or κ) to Krippendorff's benchmark band.                                                                                                        |
| [`calibrate_judge_vs_human`](#foley.eval.calibrate_judge_vs_human)(human_grades, ...)        | Compute judge-vs-human agreement and the promotion verdict (report 08 §2.3).                                                                             |
| [`render_panel_html`](#foley.eval.render_panel_html)(tasks, \*[, title])              | One self-contained HTML page for the blind `tasks` (see the module docstring).                                                                           |
| [`frechet_distance`](#foley.eval.frechet_distance)(x_ref, x_gen)                     | Fréchet distance between two embedding sets (the FAD formula).                                                                                           |
| [`kernel_audio_distance`](#foley.eval.kernel_audio_distance)(x_ref, x_gen, \*[, ...])     | Kernel Audio Distance — the unbiased RBF-MMD² between two embedding sets.                                                                                |
| [`generation_fidelity`](#foley.eval.generation_fidelity)(ref_wavs, gen_wavs, \*, ...)   | Embed two wav sets through an injected embedder and compute FAD or KAD.                                                                                  |
| [`aesthetics_verdict`](#foley.eval.aesthetics_verdict)(audio_bytes, \*, scorer)        | Score `audio_bytes` with `scorer` and compare with its `floors`; never raises.                                                                           |
| [`pam_verdict`](#foley.eval.pam_verdict)(audio_bytes, \*, scorer)               | Score `audio_bytes` with `scorer` and compare with its `floor`; never raises.                                                                            |
| [`run_taste_eval`](#foley.eval.run_taste_eval)([passages, designer, ...])          | Run `designer` over `passages` and report restraint / licence / placement / loudness.                                                                    |
| [`score_designer`](#foley.eval.score_designer)(\*[, library, intended_use, ...])   | A designer that is `foley.score` on a passage's segments (and audio, when it has some).                                                                  |
| [`load_passages`](#foley.eval.load_passages)([path])                              | Load a passage set: a JSON list of `{id, segments, audio?}`.                                                                                             |

### Classes

| [`RetrievalReport`](#foley.eval.RetrievalReport)([per_query, mean, ranks, k])      | Per-query + mean Tier-1 metrics over a golden set (JSON-friendly).                             |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|
| [`GoldenItem`](#foley.eval.GoldenItem)(id, context, expected_events, ...)     | One frozen `(context → expected sounds)` judgment (report 08 §1.3).                            |
| [`HashingBowEmbedder`](#foley.eval.HashingBowEmbedder)(\*[, dim])                     | Deterministic hashing bag-of-words text embedder (L2-normalized).                              |
| [`FitReport`](#foley.eval.FitReport)([per_item, fit_precision, ...])         | Tier-2 fit metrics over a stratified golden sample (JSON-friendly, mirrors `RetrievalReport`). |
| [`AlphaResult`](#foley.eval.AlphaResult)(alpha, level, n_units, n_raters, ...) | A judge-vs-human calibration record (surfaced as `FitReport.calibration`).                     |
| [`FidelityStamp`](#foley.eval.FidelityStamp)(embedding, toolkit, version, ...)   | Mandatory provenance for a FAD/KAD score — it is meaningless without it.                       |
| [`AestheticsScore`](#foley.eval.AestheticsScore)(axes, model, version[, toolkit])  | One clip's Audiobox Aesthetics scores, stamped with the model and toolkit version.             |
| [`AudioboxAesthetics`](#foley.eval.AudioboxAesthetics)(\*[, checkpoint, ...])         | Per-clip Audiobox Aesthetics scores computed in a separate interpreter.                        |
| [`FadtkFidelity`](#foley.eval.FadtkFidelity)(\*[, model, models, workers])       | Set-level FAD computed by `fadtk` in a separate interpreter.                                   |
| [`KadtkFidelity`](#foley.eval.KadtkFidelity)(\*[, bandwidth, device, ...])       | Set-level KAD computed by `kadtk` in a separate interpreter.                                   |
| [`Pam`](#foley.eval.Pam)(\*[, checkpoint, prompts, batch_size, ...])   | Per-clip PAM scores computed by `msclap` in a separate interpreter.                            |
| [`PamScore`](#foley.eval.PamScore)(score, segments, model, version[, ...])  | One clip's PAM score, its per-window scores, and the model and toolkit version.                |
| [`FidelityResult`](#foley.eval.FidelityResult)(metric, value, stamp[, params])    | A stamped set-level fidelity score (attached to `FitReport.fidelity`).                         |
| [`Passage`](#foley.eval.Passage)(id, segments[, audio])                    | One narration passage: its segments (what `foley.score` takes) and optional audio.             |
| [`PassageTaste`](#foley.eval.PassageTaste)(passage_id[, restraint, ...])        | The four measurements for one passage (JSON-safe via `to_dict()`).                             |
| [`TasteReport`](#foley.eval.TasteReport)(designer, passages[, thresholds])     | The tasteful-weave eval over a passage set: per passage + aggregated, plus thresholds.         |
| [`TasteThresholds`](#foley.eval.TasteThresholds)([sounds_per_sentence, ...])       | The eval's thresholds in one place (defaults: the module constants).                           |

### *class* foley.eval.AestheticsScore(axes, model, version, toolkit='audiobox_aesthetics')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One clip’s Audiobox Aesthetics scores, stamped with the model and toolkit version.

#### to_dict()

The axes and the stamp as one flat JSON-safe dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* foley.eval.AlphaResult(alpha, level, n_units, n_raters, percent_agreement, band, promoted)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A judge-vs-human calibration record (surfaced as `FitReport.calibration`).

Codifies the promotion rule in one legible object: a model judge is `promoted` to
unattended use only once its agreement with the human raters reaches the
`ALPHA_RELIABLE` band.

### *class* foley.eval.AudioboxAesthetics(`*`, checkpoint=None, batch_size=10, min_seconds=0.025, floors=None, timeout=300.0, \*\*kwargs)

Bases: [`ExternalToolkit`](foley.eval.external_toolkit.html.md#foley.eval.external_toolkit.ExternalToolkit)

Per-clip Audiobox Aesthetics scores computed in a separate interpreter.

:param those of [`ExternalToolkit`](foley.eval.external_toolkit.html.md#foley.eval.external_toolkit.ExternalToolkit) (`python`:
:param :
:param `env`:
:param `timeout`:
:param `runner`):
:param plus:
:type checkpoint: [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
:param checkpoint: A local `checkpoint.pt` (default: the Hugging Face weights,

> downloaded once into the toolkit’s `HF_HOME`; pass
> `env={"HF_HOME": ...}` to choose where).
* **Parameters:**
  * **batch_size** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Clips a forward pass.
  * **min_seconds** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – The shortest clip scored (default `AES_MIN_SECONDS`).
  * **timeout** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – Seconds before a run is abandoned (default `AES_TIMEOUT_S`;
    `None` waits forever).
  * **floors** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Mapping`](https://docs.python.org/3/library/typing.html#typing.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float)]]) – Axis → the lowest acceptable score, read by
    [`aesthetics_verdict()`](#foley.eval.aesthetics_verdict) (default none: the verdict only records).

#### check_clip(clip, `*`, sr, name)

Refuse a clip shorter than `min_seconds`, or with a NaN or infinite sample.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### failure_hints *: [Mapping](https://docs.python.org/3/library/typing.html#typing.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {"No module named 'requests'": "audiobox_aesthetics imports requests without declaring it. Install: uv venv ~/venvs/aes --python 3.11 && uv pip install --python ~/venvs/aes/bin/python audiobox_aesthetics requests; then AudioboxAesthetics(python='~/venvs/aes/bin/python') or set FOLEY_AES_PYTHON"}*

A substring of a failed run’s output → what to do about it.

#### isolation_reason *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'it brings its own torch and torchaudio, which foley does not depend on'*

Why the toolkit cannot live in foley’s environment (said when no interpreter).

### *class* foley.eval.FadtkFidelity(`*`, model=None, models=None, workers=1, \*\*kwargs)

Bases: [`ExternalFidelity`](foley.eval.external_fidelity.html.md#foley.eval.external_fidelity.ExternalFidelity)

Set-level FAD computed by `fadtk` in a separate interpreter.

:param those of [`ExternalFidelity`](foley.eval.external_fidelity.html.md#foley.eval.external_fidelity.ExternalFidelity); `model`:
:param is a key of `FADTK_MODELS`:
:type is a key of `FADTK_MODELS`: default `DEFAULT_FADTK_MODEL`

#### frames_needed(dim)

More frames than dimensions, or the covariance is singular and FAD meaningless.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### *class* foley.eval.FidelityResult(metric, value, stamp, params=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A stamped set-level fidelity score (attached to `FitReport.fidelity`).

`params` holds the settings the value depends on beyond the stamp, e.g. kadtk’s
`bandwidth` and `scale`: score a second generator against the same reference
with the same `bandwidth` for the two values to be comparable.

### *class* foley.eval.FidelityStamp(embedding, toolkit, version, n_ref, n_gen)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Mandatory provenance for a FAD/KAD score — it is meaningless without it.

FAD/KAD are not comparable across embeddings/toolkits/versions, so a bare number is
uninterpretable; this stamp makes the basis of comparison legible.

### *class* foley.eval.FitReport(per_item=dict(), fit_precision=0.0, fit_recall=0.0, fit_f1=0.0, fit_score=0.0, auto_accept_rate=0.0, n_accepted=0, n_confirmed=0, strata=dict(), calibration=None, fidelity=dict(), judge_model='', embedder_model_id='', seed=0, k=10, schema_version=1)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Tier-2 fit metrics over a stratified golden sample (JSON-friendly, mirrors `RetrievalReport`).

The fit numbers are co-emitted with the judge-vs-human `calibration` (an
[`AlphaResult`](foley.eval.reliability.html.md#foley.eval.reliability.AlphaResult) dict) so the §5 human-calibration
guardrail is legible: a `fit_precision` is only trusted where α certifies the judge.
`fidelity` holds stamped FAD/KAD results for release-level backend comparison. Both
default empty on the pure-fake path (no human labels, no generated-set wavs).

#### format_regression_diff(baseline)

A human diff of `fit_precision` vs a committed baseline (trend reporting).

The committed fit-baseline stamp is deferred until real judges produce stable
numbers; this ships the trend path only.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### gate(min_fit_precision)

The Tier-2 gate — a NO-OP returning `True` unless a floor is supplied.

Structural guarantee that Tier-2 is never a silent per-PR gate: CI passes no
floor, so this is always `True`; only the nightly/pre-release runner sets one.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *class* foley.eval.GoldenItem(id, context, expected_events, answer_clip_ids, grade, negatives=list(), labeler='llm+human', schema_version=1)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One frozen `(context → expected sounds)` judgment (report 08 §1.3).

#### id

Unique item id (e.g. `gld_0001`).

* **Type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### context

The narrative paragraph (the future SELECT input).

* **Type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### expected_events

One or more `{query, ucs_catid, layer, diegetic,
salience, ...}` dicts; `query` is the string fed to `search`.

* **Type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

#### answer_clip_ids

`{ucs_catid: [clip_id, ...]}` — the acceptable clips.

* **Type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### grade

`{clip_id: grade}` (2 ideal / 1 acceptable / 0 wrong).

* **Type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### negatives

Free-text distractors (unused by scoring; documentation).

* **Type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

#### labeler

Provenance of the labels (`llm+human` etc.).

* **Type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### schema_version

The GoldenItem schema version.

* **Type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### *class* foley.eval.HashingBowEmbedder(`*`, dim=64)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Deterministic hashing bag-of-words text embedder (L2-normalized).

Two texts sharing a token share a dimension, so cosine similarity tracks
lexical overlap — plausible *and* reproducible (a stable `hashlib` hash,
never the salted builtin `hash`). Suitable only for the eval gate /
offline retrieval regression; real retrieval uses CLAP.

#### embed_text(text)

Embed `text` (or a list of texts) -> a `(n, dim)` float32 array.

### *class* foley.eval.KadtkFidelity(`*`, bandwidth=None, device='cpu', warn_frames=100, clip_rule=None, \*\*kwargs)

Bases: [`ExternalFidelity`](foley.eval.external_fidelity.html.md#foley.eval.external_fidelity.ExternalFidelity)

Set-level KAD computed by `kadtk` in a separate interpreter.

:param those of [`ExternalFidelity`](foley.eval.external_fidelity.html.md#foley.eval.external_fidelity.ExternalFidelity):
:param plus:
:type bandwidth: [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]
:param bandwidth: The RBF bandwidth (default: kadtk’s, the median pairwise distance

> of the generated set’s embedding frames; the one used is in `params`).
* **Parameters:**
  * **device** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Where kadtk computes the kernel sums (`'cpu'`, `'cuda'`, `'mps'`).
  * **warn_frames** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]) – Warn below this many frames a set (default
    `KADTK_WARN_FRAMES`; `None` never warns).
  * **clip_rule** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`ClipRule`](foley.eval.kadtk.html.md#foley.eval.kadtk.ClipRule)]) – What each clip must be (default: the model’s in
    `KADTK_CLIP_RULES`, else any clip).

`model` is a key of `KADTK_MODELS` (default `DEFAULT_KADTK_MODEL`).

#### check_clip(clip, `*`, sr, name)

Refuse a clip `clip_rule` says kadtk would crash on, before it runs.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### failure_hints *: [Mapping](https://docs.python.org/3/library/typing.html#typing.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= {"No module named '_tkinter'": "kadtk imports turtle, which needs Tk; build the venv on a Python that has it. Install: uv venv ~/venvs/kadtk --python 3.11 --managed-python && uv pip install --python ~/venvs/kadtk/bin/python kadtk torchaudio==2.5.1; then KadtkFidelity(python='~/venvs/kadtk/bin/python') or set FOLEY_KADTK_PYTHON", '_aoti_torch_abi_version': "torchaudio does not match torch; pin torchaudio to torch's version. Install: uv venv ~/venvs/kadtk --python 3.11 --managed-python && uv pip install --python ~/venvs/kadtk/bin/python kadtk torchaudio==2.5.1; then KadtkFidelity(python='~/venvs/kadtk/bin/python') or set FOLEY_KADTK_PYTHON", 'maximum size for tensor at dimension': "kadtk pools this model's embedding per 1 s and crashes on a clip (or, for encodec-emb-48k, a last segment) shorter than that; use longer clips, or give the model a clip_rule"}*

A substring of a failed run’s output → what to do about it.

#### frames_needed(dim)

Two frames: the unbiased MMD² averages over pairs of distinct frames.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### options()

kadtk’s bandwidth and device.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* foley.eval.Pam(`*`, checkpoint=None, prompts=('the sound is clear and clean.', 'the sound is noisy and with artifacts.'), batch_size=10, device='cpu', floor=None, \*\*kwargs)

Bases: [`ExternalToolkit`](foley.eval.external_toolkit.html.md#foley.eval.external_toolkit.ExternalToolkit)

Per-clip PAM scores computed by `msclap` in a separate interpreter.

:param those of [`ExternalToolkit`](foley.eval.external_toolkit.html.md#foley.eval.external_toolkit.ExternalToolkit) (`python`:
:param :
:param default `$FOLEY_PAM_PYTHON`; `env`:
:param e.g. `{"HF_HOME": ...}` to choose where:
:param the weights go; `timeout`; `runner`):
:param plus:
:type checkpoint: [`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
:param checkpoint: A local `CLAP_weights_2023.pth` (default: downloaded once into the

> interpreter’s `HF_HOME`).
* **Parameters:**
  * **prompts** ([`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – The prompts, the clean one first (default `PAM_PROMPTS`; others
    give a PAM-style score, not PAM’s).
  * **batch_size** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Windows a forward pass.
  * **device** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Where the model runs (`'cpu'`, `'cuda'`, `'mps'`).
  * **floor** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – The lowest acceptable score in `[0, 1]`, read by [`pam_verdict()`](#foley.eval.pam_verdict)
    (a clip below it is flagged `low`, never quarantined). Default none: the
    verdict only records (no floor is calibrated for SFX).

#### check_clip(clip, `*`, sr, name)

Refuse an empty clip, or one with a NaN or infinite sample.

A short clip is scored: PAM tiles it to one 7 s window.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### isolation_reason *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= 'it pins numpy<2 and brings its own torch'*

Why the toolkit cannot live in foley’s environment (said when no interpreter).

### *class* foley.eval.PamScore(score, segments, model, version, toolkit='msclap')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One clip’s PAM score, its per-window scores, and the model and toolkit version.

#### to_dict()

The score, the window scores and the stamp as one JSON-safe dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* foley.eval.Passage(id, segments, audio=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One narration passage: its segments (what `foley.score` takes) and optional audio.

`audio` (a path, bytes, or a 48 kHz ndarray) makes the default designer weave, which
is what the loudness metric needs.

#### *property* text *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

The passage as one transcript.

### *class* foley.eval.PassageTaste(passage_id, restraint=dict(), licence=list(), placement=list(), alignment=None, loudness=None, error=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The four measurements for one passage (JSON-safe via [`to_dict()`](#foley.eval.PassageTaste.to_dict)).

#### *property* aligned *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether the word timings came from a real alignment (not the fake’s estimates).

`"cached"` timings (carried on the timeline from an earlier weave) count as
aligned: the eval cannot tell what produced them, so a cache of estimates passes.

#### *property* licence_clean_share *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[float](https://docs.python.org/3/builtins/functions.html#float)]*

Share of placed sounds the licence gate keeps (`None` when nothing was placed).

#### *property* placement_ok_share *: [Optional](https://docs.python.org/3/library/typing.html#typing.Optional)[[float](https://docs.python.org/3/builtins/functions.html#float)]*

Share of placed sounds within the placement tolerance.

#### to_dict()

Plain, JSON-safe dict (with the derived shares).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### *class* foley.eval.RetrievalReport(per_query=dict(), mean=dict(), ranks=dict(), k=10)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Per-query + mean Tier-1 metrics over a golden set (JSON-friendly).

#### format_regression_diff(baseline)

A human diff for a failing gate: mean vs baseline + the worst queries.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### *class* foley.eval.TasteReport(designer, passages, thresholds=TasteThresholds())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The tasteful-weave eval over a passage set: per passage + aggregated, plus thresholds.

#### summary()

The aggregate numbers (pooled over sounds, or over passages for the band/loudness).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### to_dict()

Plain, JSON-safe dict: designer, thresholds, summary, per-passage rows.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

#### to_markdown()

A short markdown rendering: the aggregate table, then one row per passage.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### *class* foley.eval.TasteThresholds(sounds_per_sentence=(0.1, 1.0), licence_clean_target=1.0, placement_tolerance_s=0.25, loudness_tolerance_lu=1.0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The eval’s thresholds in one place (defaults: the module constants).

#### to_dict()

Plain, JSON-safe dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### foley.eval.aesthetics_verdict(audio_bytes, `*`, scorer)

Score `audio_bytes` with `scorer` and compare with its `floors`; never raises.

* **Returns:**
  `status` (`scored` | `ok` | `low` | `unchecked`),
  and the four axes (`None` for a non-finite one), `model`, `toolkit` and
  `version` when scored, plus `floors` and the axes `below` them when the
  scorer has floors; or a short `reason` (`_reason()`: no paths, no program
  output) when not scored: no interpreter, a clip too short, a timeout, a crash,
  a scorer answering anything but one well-formed score.
* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

```pycon
>>> import numpy as np
>>> from foley.audio import encode
>>> clip = encode(np.zeros(1600), 16000)
>>> aesthetics_verdict(clip, scorer=lambda wavs, *, sr: [])["reason"]
'ValueError: the scorer returned 0 scores for 1 clip'
```

### foley.eval.average_precision_at_k(qrels_q, run_q, k=10, `*`, rel_lvl=1)

Average precision (trec_eval `map`: divide by TOTAL relevant, not `min(R,k)`).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.build_eval_library(`*`, embedder=None, manifest_path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/corpus.json'))

Build the ephemeral Ring-0 eval library (stem ids + injected caption vectors).

Each manifest clip becomes a [`SoundRecord`](foley.base.html.md#foley.base.SoundRecord) with id
`ring0:<stem>` and a vector = `embedder.embed_text(caption + tags)` — so
both the vector and BM25 legs carry the caption bag-of-words and the answer
clip lands at integer rank 1 (deterministic, cross-platform).

* **Parameters:**
  * **embedder** – A text embedder (default: [`HashingBowEmbedder`](#foley.eval.HashingBowEmbedder)).
  * **manifest_path** – The Ring-0 `manifest.json` (default: the bundled fixture).
* **Returns:**
  A populated in-memory [`SoundLibrary`](foley.index.library.html.md#foley.index.library.SoundLibrary).

### foley.eval.build_run(candidates)

Turn an ordered `search()` result into a run row with distinct scores.

Assigns each candidate a strictly-descending integer score
(`len - rank`) in the order returned, so the run carries \*\*no score
ties\*\* and `_ranked_ids()` reproduces the search ranking exactly — the
determinism the gate relies on. The doc id is `candidate.sound.id`.

* **Parameters:**
  **candidates** – An ordered `list[Candidate]` from
  [`foley.index.library.SoundLibrary.search()`](foley.index.library.html.md#foley.index.library.SoundLibrary.search) (best first).
* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`float`](https://docs.python.org/3/builtins/functions.html#float)]
* **Returns:**
  `{clip_id: score}` with distinct descending scores.

### foley.eval.calibrate_judge_vs_human(human_grades, judge_grades, `*`, level='ordinal')

Compute judge-vs-human agreement and the promotion verdict (report 08 §2.3).

Stacks the human rating row(s) and the model-judge row into one reliability matrix
and returns an [`AlphaResult`](#foley.eval.AlphaResult); `promoted` is `True` iff α reaches the
reliable band — the model judge may then be trusted unattended on that slice.

* **Parameters:**
  * **human_grades** – A 1-D per-unit human grade sequence, or a 2-D `(humans × units)`
    matrix (`nan` = missing).
  * **judge_grades** – The model judge’s 1-D per-unit grades (`nan` = missing).
  * **level** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – The measurement level (default `'ordinal'`).
* **Return type:**
  [`AlphaResult`](foley.eval.reliability.html.md#foley.eval.reliability.AlphaResult)
* **Returns:**
  An [`AlphaResult`](#foley.eval.AlphaResult).

### foley.eval.check_fit_baseline(report, baseline, `*`, level='judge', sample=None, seed_path=None, manifest_path=None)

Gate `report` against a committed fit baseline: `(passed, message)`.

Passes when `fit_precision >= value - tolerance`. A report measured under a different
judge, embedder, rung, sample, seed or `k` than the baseline’s `run` is not
comparable and **fails** with a message saying so (re-stamp with
`foley eval-fit --update-baseline`), never a silent pass. So does a golden set that
no longer matches the baseline’s stamp, when `seed_path` and `manifest_path` are given.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### foley.eval.evaluate_run(run, qrels, `*`, k=10, metrics=('ndcg@10', 'recall@10', 'map@10', 'mrr@10'), rel_lvl=1)

Score a `run` against `qrels`, returning a [`RetrievalReport`](#foley.eval.RetrievalReport).

Only query ids present in `qrels` are scored (a run row without a
ground-truth judgment is ignored). `ranks` records, per query, the 1-based
rank of the highest-graded answer (for the failure diff).

* **Return type:**
  [`RetrievalReport`](foley.eval.retrieval.html.md#foley.eval.retrieval.RetrievalReport)

### foley.eval.fit_f1(matches, relevants)

The harmonic mean of [`fit_precision()`](#foley.eval.fit_precision) and [`fit_recall()`](#foley.eval.fit_recall).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.fit_precision(matches, relevants)

Fraction of judge-accepted candidates that are actually gold-relevant.

`TP / (TP + FP)` where a candidate is a positive iff the fit-judge said `match`
and gold-relevant iff its golden grade ≥ 1. This measures the JUDGE’s auto-accept
*purity* (a low value ⇒ the judge waves through wrong clips) — NOT the ranker. Pure,
closed-form, and the decisive correctness oracle (the Ring-0 + fake-judge plumbing
makes the end-to-end value tautological, so the metric math is tested in isolation).

* **Parameters:**
  * **matches** ([`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – Per-candidate fit-judge `match` booleans.
  * **relevants** ([`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – Per-candidate gold-relevance booleans (grade ≥ 1).
* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)
* **Returns:**
  The fit precision in `[0, 1]` (`0.0` when nothing was accepted).

### foley.eval.fit_recall(matches, relevants)

`TP / (TP + FN)` — of the gold-relevant candidates, how many the judge confirmed.

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.frechet_distance(x_ref, x_gen)

Fréchet distance between two embedding sets (the FAD formula).

`‖μ_r − μ_g‖² + Tr(Σ_r + Σ_g − 2(Σ_r Σ_g)^½)` — lower = the generated set’s
embedding distribution is closer to the reference. Feed PANNs Wavegram-Logmel
embeddings for “FAD-P”, or CLAP for a domain-matched FAD.

* **Parameters:**
  * **x_ref** – Reference embeddings `(n_ref, d)`.
  * **x_gen** – Generated embeddings `(n_gen, d)`.
* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)
* **Returns:**
  The FAD as a `float` (`≥ 0` up to numerical round-off; `~0` for identical
  distributions).

### foley.eval.generation_fidelity(ref_wavs, gen_wavs, `*`, embedder, sr=48000, metric='fad', toolkit='foley-numpy', version='1')

Embed two wav sets through an injected embedder and compute FAD or KAD.

The real fidelity path is a **zero-call-site-change embedder swap**: a fake /
hashing embedder in CI, PANNs / CLAP (`foley[fit]`) in prod. The embedder’s
`model_id` is stamped into the result.

* **Parameters:**
  * **ref_wavs** – An iterable of reference waveforms (1-D arrays).
  * **gen_wavs** – An iterable of generated waveforms (1-D arrays).
  * **embedder** – An object with `embed_audio(wav, sr) -> vector` and `model_id`.
  * **sr** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The sample rate passed to `embed_audio`.
  * **metric** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – `'fad'` (default) or `'kad'`.
  * **toolkit** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Provenance label for the stamp (default `'foley-numpy'`).
  * **version** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – Provenance version for the stamp.
* **Return type:**
  [`FidelityResult`](foley.eval.fidelity.html.md#foley.eval.fidelity.FidelityResult)
* **Returns:**
  A [`FidelityResult`](#foley.eval.FidelityResult) carrying the score and its [`FidelityStamp`](#foley.eval.FidelityStamp).

### foley.eval.is_stale(baseline, `*`, seed_path, manifest_path)

True if the baseline’s fixture stamps no longer match the fixtures on disk.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### foley.eval.kernel_audio_distance(x_ref, x_gen, `*`, bandwidth=None)

Kernel Audio Distance — the unbiased RBF-MMD² between two embedding sets.

Distribution-free and small-sample-convergent; preferred over FAD for the small
reference/generated sets of early-stage eval. The diagonal (same-sample) kernel terms
are dropped (the unbiased estimator), so it is centred on 0 for two sets from one
distribution and is then negative about half the time; small sets make that
spread wide, so a value near 0 means “indistinguishable”, not “identical”.

* **Parameters:**
  * **x_ref** – Reference embeddings `(n_ref, d)`.
  * **x_gen** – Generated embeddings `(n_gen, d)`.
  * **bandwidth** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`float`](https://docs.python.org/3/builtins/functions.html#float)]) – RBF bandwidth σ (default: the median heuristic over the pooled set).
* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)
* **Returns:**
  The unbiased MMD² as a `float`.

### foley.eval.krippendorff_alpha(reliability_data, `*`, level='ordinal', value_domain=None)

Krippendorff’s α over `(raters × units)` ratings (`nan` = missing).

An adapter over `lacing.quality.krippendorff_alpha()`, the fleet’s one
implementation (lacing#115). `α = 1 − D_o/D_e` — 1 is perfect agreement, ~0 is
chance, negative is systematic disagreement. Missing ratings are tolerated (units with
< 2 ratings are dropped, no imputation).

foley’s own conventions, pinned by tests: the default level is `'ordinal'` (foley’s
0–3 grades), and where no unit has two ratings (or the data hold fewer than two
distinct values) the result is `1.0`, where lacing raises.

* **Parameters:**
  * **reliability_data** – A 2-D array-like `(raters × units)`; `nan`, `None` or a
    masked cell = missing. Anything else than 2-D is a `ValueError`.
  * **level** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str)) – `'ordinal'` (default) | `'nominal'` | `'interval'`.
  * **value_domain** – Optional explicit value set. A rating outside it is refused
    (`ValueError`); a label unobserved by every rater changes nothing.
* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)
* **Returns:**
  α as a bare `float` (`1.0` when there is no expected disagreement, `D_e = 0`).

### foley.eval.load_baseline(path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/baseline.json'))

Load the committed baseline dict from `path`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### foley.eval.load_golden(path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/seed.json'))

Load and validate the frozen golden set from `path` (JSON list).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`GoldenItem`](foley.eval.golden.html.md#foley.eval.golden.GoldenItem)]

### foley.eval.load_passages(path=PosixPath('/home/runner/work/foley/foley/foley/data/taste/passages.json'))

Load a passage set: a JSON list of `{id, segments, audio?}`.

A relative `audio` path resolves against the JSON file’s folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Passage`](foley.eval.taste.html.md#foley.eval.taste.Passage)]

### foley.eval.mean_over_queries(values)

Macro-average of per-query metric values (0.0 for an empty list).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.mrr_at_k(qrels_q, run_q, k=10, `*`, rel_lvl=1)

Reciprocal rank of the first relevant doc in the top-`k` (0.0 if none).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.ndcg_at_k(qrels_q, run_q, k=10)

Normalized DCG at `k` with linear gains (0.0 when no graded answer).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.pam_verdict(audio_bytes, `*`, scorer)

Score `audio_bytes` with `scorer` and compare with its `floor`; never raises.

* **Returns:**
  `status` (`scored` | `ok` | `low` | `unchecked`),
  and `pam` (`None` when not finite), its window `segments`, `model`,
  `toolkit` and `version` when scored, plus `floor` when the scorer has one;
  or a short `reason` (no paths, no program output) when not scored.
* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

```pycon
>>> import numpy as np
>>> from foley.audio import encode
>>> clip = encode(np.zeros(1600), 16000)
>>> pam_verdict(clip, scorer=lambda wavs, *, sr: [])["reason"]
'ValueError: the scorer returned 0 scores for 1 clip'
>>> one = PamScore(score=0.68, segments=(0.68,), model="m", version="v")
>>> pam_verdict(clip, scorer=lambda wavs, *, sr: [one])["status"]
'scored'
```

### foley.eval.percent_agreement(reliability_data)

Raw pairwise percent agreement, reported ALONGSIDE α (report 08 §2.3).

On foley’s skewed ‘most candidates irrelevant’ label distribution a chance-corrected
α can look pessimistic, so the uncorrected agreement is co-reported for context.

* **Parameters:**
  **reliability_data** – A 2-D array-like `(raters × units)`; `nan` = missing.
* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)
* **Returns:**
  The fraction of same-unit rater pairs that agree (`0.0` if no pairs).

### foley.eval.precision_at_k(qrels_q, run_q, k=10, `*`, rel_lvl=1)

Fraction of the top-`k` that is relevant (denominator is literal `k`).

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.recall_at_k(qrels_q, run_q, k=10, `*`, rel_lvl=1)

Fraction of ALL relevant docs (grade ≥ `rel_lvl`) retrieved in the top-`k`.

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### foley.eval.reliability_band(alpha)

Map an α (or κ) to Krippendorff’s benchmark band.

* **Parameters:**
  **alpha** ([`float`](https://docs.python.org/3/builtins/functions.html#float)) – A reliability coefficient in `(-∞, 1]`.
* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
* **Returns:**
  `'reliable'` (α ≥ 0.8), `'tentative'` (0.667 ≤ α < 0.8), else
  `'revise-rubric'`.

### foley.eval.render_panel_html(tasks, `*`, title='Listening panel')

One self-contained HTML page for the blind `tasks` (see the module docstring).

The tasks are embedded as JSON, so the page needs nothing but the audio files their
`clip` paths name. Save the result next to the audio and open or host it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### foley.eval.run_fit_eval(`*`, golden=None, golden_path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/seed.json'), sample=None, strata_keys=('family', 'diegetic'), fit_judge=None, embedder=None, level=VerifyLevel.judge, seed=0, k=10, llm=None)

Run the Tier-2 fit eval over a stratified golden sample → a [`FitReport`](#foley.eval.FitReport).

Composes the Tier-1 golden builders + the #7 SELECT loop, applies the authoritative
fit-judge as an independent audit, and aggregates fit-precision/recall/F1 + fit-score

+ auto-accept-rate, with a per-stratum breakdown. Report-only unless
  `min_fit_precision` is supplied.

* **Parameters:**
  * **golden** – A pre-loaded golden list (default: load `golden_path`).
  * **golden_path** – The golden JSON (default: the bundled Ring-0 seed set).
  * **sample** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]) – The stratified sample cap (default: the whole set — the cost gate).
  * **strata_keys** – The stratification axes (default `('family', 'diegetic')`).
  * **fit_judge** – The injected authoritative [`Judge`](foley.agent.protocols.html.md#foley.agent.protocols.Judge)
    (default: `foley.agent.verify._default_fit_judge()` for `llm` — the
    hermetic fake unless `llm` / `$FOLEY_LLM` opts in).
  * **embedder** – The Ring-0 text/​audio embedder (default: [`HashingBowEmbedder`](#foley.eval.HashingBowEmbedder)).
  * **level** ([`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`VerifyLevel`](foley.base.html.md#foley.base.VerifyLevel)) – The verify rung the fit-judge audits at — `'listen'` or `'judge'`
    (default `VerifyLevel.judge`). `'clap'` is rejected: it never invokes the
    fit-judge (it only re-runs the retrieval clap gate), so it cannot measure fit.
  * **seed** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The sampling RNG seed.
  * **k** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The retrieval shortlist depth per event.
* **Return type:**
  [`FitReport`](foley.eval.fit.html.md#foley.eval.fit.FitReport)
* **Returns:**
  A [`FitReport`](#foley.eval.FitReport). Gating is the caller’s job via [`FitReport.gate()`](#foley.eval.FitReport.gate).
* **Raises:**
  [**ValueError**](https://docs.python.org/3/builtins/exceptions.html#ValueError) – If `level` is `'clap'` (fit judging requires a listen/judge rung).

### foley.eval.run_ring0_retrieval_eval(`*`, k=10, golden_path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/seed.json'), embedder=None)

Score the golden set’s queries against the Ring-0 library — the gate input.

Runs every golden `expected_events[].query` through the real
`SoundLibrary.search()` path (vector ⊕ BM25 ⊕ RRF) and evaluates the
resulting runs against the golden qrels.

* **Parameters:**
  * **k** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – Retrieval cutoff (and the metric `@k`).
  * **golden_path** – The golden set JSON.
  * **embedder** – The eval embedder (default: [`HashingBowEmbedder`](#foley.eval.HashingBowEmbedder)).
* **Return type:**
  [`RetrievalReport`](foley.eval.retrieval.html.md#foley.eval.retrieval.RetrievalReport)
* **Returns:**
  A [`RetrievalReport`](#foley.eval.RetrievalReport) (per-query + mean [nDCG@10](mailto:nDCG@10) / recall / mAP / MRR).

### foley.eval.run_taste_eval(passages=None, `*`, designer=None, library=None, intended_use=None, thresholds=TasteThresholds(sounds_per_sentence=(0.1, 1.0), licence_clean_target=1.0, placement_tolerance_s=0.25, loudness_tolerance_lu=1.0))

Run `designer` over `passages` and report restraint / licence / placement / loudness.

Report-only: nothing here fails a build. A passage whose *designer* raises is recorded
with its error and left out of the aggregates; a malformed passage set is refused up
front (`ValueError` naming every bad passage), and a metric bug raises.

* **Parameters:**
  * **passages** ([`Union`](https://docs.python.org/3/library/typing.html#typing.Union)[[`None`](https://docs.python.org/3/builtins/constants.html#None), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path), [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)]) – The passage set: `None` (the shipped set), a JSON path, or an iterable
    of [`Passage`](#foley.eval.Passage) / `{id, segments, audio?}` dicts.
  * **designer** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`Passage`](foley.eval.taste.html.md#foley.eval.taste.Passage)], [`ScoreResult`](foley.html.md#foley.ScoreResult)]]) – `passage -> ScoreResult` (default: [`score_designer()`](#foley.eval.score_designer) over `library`).
  * **library** – The library the designer draws from, used for the licence check. Default:
    `eval_library()` with the default designer, else `foley`’s default library.
  * **intended_use** – The rights intent (default: commercial publishing, as `foley.score`).
  * **thresholds** ([`TasteThresholds`](foley.eval.taste.html.md#foley.eval.taste.TasteThresholds)) – A [`TasteThresholds`](#foley.eval.TasteThresholds) (default: the module constants); echoed
    in the report.
* **Return type:**
  [`TasteReport`](foley.eval.taste.html.md#foley.eval.taste.TasteReport)
* **Returns:**
  A [`TasteReport`](#foley.eval.TasteReport) (`to_dict()` for JSON, `to_markdown()` for people).

### foley.eval.score_designer(`*`, library=None, intended_use=None, llm='fake', generate=False, aligner=None, \*\*score_kwargs)

A designer that is `foley.score` on a passage’s segments (and audio, when it has some).

Defaults are the offline, deterministic ones: the fake LLM, no generation fallback
(`Budget(allow_generate=False, max_usd=0)`) and the fake aligner (even with
`foley[align]` installed), so nothing is fetched, generated or paid and runs repeat.
`generate=True`, `llm=None` (`$FOLEY_LLM`) and a real `aligner` give the
production behaviour.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`Passage`](foley.eval.taste.html.md#foley.eval.taste.Passage)], [`ScoreResult`](foley.html.md#foley.ScoreResult)]

### foley.eval.stratified_sample(units, `*`, strata_keys, sample, seed)

Deterministic seeded stratified draw over `units` — the cost gate.

Round-robins across strata (so an easy family cannot dominate a capped sample);
`sample=None` keeps the full set. Each unit is `(GoldenItem, event_index,
event_dict)`.

* **Parameters:**
  * **units** ([`list`](https://docs.python.org/3/builtins/stdtypes.html#list)) – The full `(item, ev_idx, ev_dict)` unit list.
  * **strata_keys** – The stratification axes (e.g. `('family', 'diegetic')`).
  * **sample** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]) – The total draw size, or `None` for all.
  * **seed** ([`int`](https://docs.python.org/3/builtins/functions.html#int)) – The RNG seed (reproducibility).
* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

### foley.eval.to_qrels(golden)

Flatten the golden set into TREC qrels: `{query_id: {clip_id: grade}}`.

One qrels row per `(item, event)` — `query_id = f"{item.id}::{event_idx}"`
— future-proofing multi-event items (seed items are single-event today). Each
clip in `answer_clip_ids` carries its `grade`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]

### foley.eval.write_baseline(report, `*`, path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/baseline.json'), metric='ndcg@10', tolerance=0.02, seed_path, manifest_path, embedder_model_id='foley-eval/hashing-bow-v1', dim=64, rrf_k=60, updated_at, n_items, revision='gld-v1')

Write a fresh baseline from `report` (the `--update-baseline` action).

Records the mean metric value plus sha256 stamps of the seed + manifest so a
later fixture edit is detected. `updated_at` is passed in (not read from the
clock) so the caller controls reproducibility. `revision` labels the golden-set
generation (bumped when the frozen set is regrown).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)
* **Returns:**
  The baseline dict that was written.

### foley.eval.write_fit_baseline(report, `*`, path=PosixPath('/home/runner/work/foley/foley/foley/data/golden/fit_baseline.json'), level='judge', sample=None, tolerance=0.02, seed_path, manifest_path, updated_at, n_items, revision='gld-v1')

Write a fresh Tier-2 fit baseline from a [`FitReport`](foley.eval.fit.html.md#foley.eval.fit.FitReport).

The sibling of [`write_baseline()`](#foley.eval.write_baseline): the committed number is `fit_precision` with the
same fixture stamps (so a golden-set edit is detected) plus the run it was measured
under (judge, embedder, rung, sample, seed, `k`). The committed file is stamped on the
hermetic path (the deterministic fake judge, no network); re-stamp it with a real judge
once its numbers are stable, which records that judge in `run`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### Modules

| [`bradley_terry`](foley.eval.bradley_terry.html.md#module-foley.eval.bradley_terry)         | Bradley-Terry ranking from pairwise preferences (2AFC human panels; #49).                                                                                                                |
|--------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`panel`](foley.eval.panel.html.md#module-foley.eval.panel)                         | Human-panel infrastructure: blind tasks, a listening page, responses, and the calibration feed (#49).                                                                                    |
| [`aesthetics`](foley.eval.aesthetics.html.md#module-foley.eval.aesthetics)               | Per-clip generation quality from Meta's Audiobox Aesthetics, run in its own interpreter (#262).                                                                                          |
| [`baseline`](foley.eval.baseline.html.md#module-foley.eval.baseline)                   | The committed nDCG baseline — the PR gate's SSOT + staleness stamps.                                                                                                                     |
| [`clip_checks`](foley.eval.clip_checks.html.md#module-foley.eval.clip_checks)             | The per-clip scorers `foley.generate` can run on each stored clip: one table (#277).                                                                                                     |
| [`embedder`](foley.eval.embedder.html.md#module-foley.eval.embedder)                   | A deterministic, numpy-only text embedder for the retrieval eval gate.                                                                                                                   |
| [`external_fidelity`](foley.eval.external_fidelity.html.md#module-foley.eval.external_fidelity) | Set-level fidelity from a reference toolkit run in its own interpreter (#48, #262).                                                                                                      |
| [`external_toolkit`](foley.eval.external_toolkit.html.md#module-foley.eval.external_toolkit)   | A reference toolkit run in its own interpreter: the part every adapter shares (#48, #262).                                                                                               |
| [`fadtk`](foley.eval.fadtk.html.md#module-foley.eval.fadtk)                         | Reference FAD from Microsoft's `fadtk`, run in its own interpreter (#48).                                                                                                                |
| [`fidelity`](foley.eval.fidelity.html.md#module-foley.eval.fidelity)                   | Set-level generation-fidelity — Fréchet Audio Distance (FAD) + Kernel Audio Distance (KAD).                                                                                              |
| [`fit`](foley.eval.fit.html.md#module-foley.eval.fit)                             | Tier-2 fit evaluation — "does the accepted clip actually match the intent?" (report 08 §2/§5).                                                                                           |
| [`golden`](foley.eval.golden.html.md#module-foley.eval.golden)                       | The frozen golden set + the deterministic Ring-0 retrieval harness.                                                                                                                      |
| [`kadtk`](foley.eval.kadtk.html.md#module-foley.eval.kadtk)                         | Reference KAD from `kadtk`, run in its own interpreter (#262).                                                                                                                           |
| [`pam`](foley.eval.pam.html.md#module-foley.eval.pam)                             | Per-clip, reference-free audio quality from PAM, run in an `msclap` interpreter (#262).                                                                                                  |
| [`panel_page`](foley.eval.panel_page.html.md#module-foley.eval.panel_page)               | A self-contained listening page for a human panel (#49): open it in a browser, rate, download.                                                                                           |
| [`prompt_match`](foley.eval.prompt_match.html.md#module-foley.eval.prompt_match)           | Calibrate the prompt-match threshold of a text-audio embedder on a labelled set (#111).                                                                                                  |
| [`reliability`](foley.eval.reliability.html.md#module-foley.eval.reliability)             | Inter-rater reliability — Krippendorff's α + the judge-vs-human calibration guardrail.                                                                                                   |
| [`retrieval`](foley.eval.retrieval.html.md#module-foley.eval.retrieval)                 | Tier-1 retrieval metrics + run assembly — pure stdlib, CI-safe, ranx-exact.                                                                                                              |
| [`taste`](foley.eval.taste.html.md#module-foley.eval.taste)                         | The "tasteful weave" eval: does a sound designer produce a *restrained, clean, well-placed* result?                                                                                      |
| [`toolkit_driver`](foley.eval.toolkit_driver.html.md#module-foley.eval.toolkit_driver)       | The script [`foley.eval.external_toolkit.ExternalToolkit`](foley.eval.external_toolkit.html.md#foley.eval.external_toolkit.ExternalToolkit) runs inside a toolkit's interpreter. |
