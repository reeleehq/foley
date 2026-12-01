"""Onboarding — check what foley needs, tell the user how to get it (accompy-style, #12).

Generalizes WEAVE's binary-only :mod:`foley.weave.requirements` into a single
capability audit across everything foley can optionally use: **system binaries**
(``ffmpeg`` / ``rubberband`` — reused verbatim from the WEAVE SSOT), **API keys**
(derived from each source adapter's declared ``config['auth']`` — one SSOT for the env
var + sign-up URL), and **importable extras** (``py2mcp`` for the MCP server, the CLAP /
index / provenance stacks). A :class:`~foley.weave.requirements.Requirement` carries a
``probe`` discriminator (``binary`` / ``env`` / ``importable``) so one dispatch handles
all three. Nothing here runs an installer — it surfaces the exact per-platform command
or sign-up URL so the user (or agent) can opt in. Stdlib-only; keeps ``import foley``
dol-only.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys

from .weave.requirements import REQUIREMENTS as _WEAVE_REQUIREMENTS
from .weave.requirements import Requirement, _install_hint

#: Extra LLM/agent API key not tied to a source adapter (the SELECT agent's real path).
_ANTHROPIC_KEY = Requirement(
    name="ANTHROPIC_API_KEY",
    purpose="the LLM-backed SELECT agent (foley[agent]); the deterministic fakes need no key",
    url="https://console.anthropic.com/settings/keys",
    install={},
    probe="env",
)

#: Importable extras that unlock a capability when installed.
_IMPORTABLE_REQUIREMENTS = {
    "onnxruntime": Requirement(
        name="onnxruntime",
        purpose="the prompt-match check on a small host, no torch (foley[clap-onnx])",
        url="https://pypi.org/project/onnxruntime/",
        install={"any": "pip install 'foley[clap-onnx]'"},
        probe="importable",
    ),
    "py2mcp": Requirement(
        name="py2mcp",
        purpose="serve foley to agents over MCP (foley[mcp])",
        url="https://pypi.org/project/py2mcp/",
        install={"any": "pip install 'foley[mcp]'"},
        probe="importable",
    ),
}


def _resolve(ref: str):
    """The callable named ``"package.module:function"``."""
    module, _, attr = ref.partition(":")
    return getattr(importlib.import_module(module), attr)


def _derive_runtime_requirements() -> "dict[str, Requirement]":
    """Derive a requirement for each source that needs a local runtime set up.

    A source declares ``SOURCE_CONFIG["runtime"] = {"name", "purpose", "url", "ready",
    "setup"}``: ``ready`` and ``setup`` are ``"module:function"`` references (resolved
    only when asked), the first returning whether the runtime is in place, the second
    the shell command that installs it. The runtime is not a pip extra (a model
    checkout, a binary), so it is probed with ``probe="runtime"``.
    """
    from .sources.registry import SOURCE_REGISTRY, discover_sources

    discover_sources()
    reqs: "dict[str, Requirement]" = {}
    for entry in SOURCE_REGISTRY.values():
        runtime = entry["config"].get("runtime")
        if not runtime:
            continue
        hint = _resolve(runtime["setup"])(entry["config"])
        if runtime["name"] in reqs:
            raise ValueError(f"two sources declare the runtime {runtime['name']!r}")
        reqs[runtime["name"]] = Requirement(
            name=runtime["name"],
            purpose=runtime["purpose"],
            url=runtime.get("url", ""),
            install={"darwin": hint, "linux": hint},
            probe="runtime",
        )
    return reqs


def _runtime_ready(name: str) -> bool:
    """Whether the local runtime named ``name`` (a source's ``runtime`` block) is in place."""
    from .sources.registry import SOURCE_REGISTRY, discover_sources

    discover_sources()
    for entry in SOURCE_REGISTRY.values():
        runtime = entry["config"].get("runtime") or {}
        if runtime.get("name") == name:
            return bool(_resolve(runtime["ready"])(entry["config"]))
    return False


#: How each ``probe`` kind checks availability.
_PROBES = {
    "binary": lambda name: shutil.which(name) is not None,
    "env": lambda name: (
        any(os.environ.get(v) for v in _key_env_vars(name)) or _key_is_bound(name)
    ),
    "importable": lambda name: importlib.util.find_spec(name) is not None,
    "runtime": _runtime_ready,
}


def _key_env_vars(env_var: str) -> "tuple[str, ...]":
    """``env_var`` and the fleet aliases a source declares for it (``ELEVEN_API_KEY``)."""
    from .sources.base import auth_env_vars
    from .sources.registry import SOURCE_REGISTRY

    names = [env_var]
    for entry in SOURCE_REGISTRY.values():
        found = auth_env_vars(entry["config"])
        if found and found[0] == env_var:
            names.extend(found[1:])
    return tuple(dict.fromkeys(names))


def _key_is_bound(env_var: str) -> bool:
    """Whether a source whose key lives in ``env_var`` has a per-request key bound (#98).

    A server binds a user's key with :func:`foley.using_source_accounts` (or
    ``ocracy.kit.using_credentials``); the source is then configured for that request
    even though the env var is unset.
    """
    from ocracy.kit import current_credentials

    from .sources.registry import SOURCE_REGISTRY

    bound = current_credentials()
    return any(
        bound.get(name)
        for name, entry in SOURCE_REGISTRY.items()
        if (entry["config"].get("auth") or {}).get("env_var") == env_var
    )


def _derive_key_requirements() -> "dict[str, Requirement]":
    """Derive the per-source API-key requirements from each ``SOURCE_CONFIG['auth']``.

    The env-var name and sign-up URL live in the source config (SSOT), so this never
    hard-codes them. Sources with no ``auth`` (e.g. local stable-audio) contribute none.
    """
    from .sources.registry import SOURCE_REGISTRY, discover_sources

    discover_sources()
    reqs: "dict[str, Requirement]" = {}
    for name, entry in SOURCE_REGISTRY.items():
        auth = entry["config"].get("auth") or {}
        env_var = auth.get("env_var")
        if not env_var:
            continue
        reqs[env_var] = Requirement(
            name=env_var,
            purpose=(
                f"the {auth['extra']} sources (foley[{auth['extra']}])"
                if auth.get("extra")
                else f"the {name} source adapter (foley[{name}])"
            ),
            url=auth.get("apply_url", ""),
            install={},
            probe="env",
        )
    return reqs


def build_requirements() -> "dict[str, Requirement]":
    """Assemble the full requirement set: system binaries + API keys + importable extras."""
    reqs: "dict[str, Requirement]" = dict(_WEAVE_REQUIREMENTS)  # ffmpeg / rubberband
    reqs.update(
        _derive_key_requirements()
    )  # FREESOUND_API_KEY / ELEVENLABS_API_KEY / …
    reqs[_ANTHROPIC_KEY.name] = _ANTHROPIC_KEY
    reqs.update(_IMPORTABLE_REQUIREMENTS)  # py2mcp
    for name, req in _derive_runtime_requirements().items():
        if name in reqs:
            raise ValueError(
                f"runtime requirement {name!r} collides with another requirement"
            )
        reqs[name] = req
    return reqs


#: Other names a listed key is also read under, beyond a source's own
#: ``env_var_aliases`` (same provider, other auth form). FAL_API_KEY: the fal
#: adapter and falaw read it too.
_EXTRA_KEY_ALIASES: "dict[str, tuple[str, ...]]" = {
    "ANTHROPIC_API_KEY": ("ANTHROPIC_AUTH_TOKEN",),
    "FAL_KEY": ("FAL_API_KEY",),
}


#: Keys foley reads that belong to no source (#319):
#: ``{provider: (env vars, unlocks, cost, also required)}``.
#: ``FOLEY_LLM_API_KEY`` goes to the OpenAI-compatible endpoint the SELECT rungs use
#: (:mod:`foley.agent.local_llm`), which may be a remote one that bills;
#: ``FOLEY_MCP_TOKEN`` is the bearer token(s) ``foley-mcp --http`` requires of clients.
_OWN_KEYS: "dict[str, tuple[tuple[str, ...], str, str]]" = {
    "foley-llm": (
        ("FOLEY_LLM_API_KEY",),
        "foley: the OpenAI-compatible LLM endpoint of FOLEY_LLM_BASE_URL (SELECT rungs)",
        "a remote endpoint may bill per token; a local one (Ollama, llama.cpp) is free",
        ("FOLEY_LLM_BASE_URL",),
    ),
    "foley-mcp": (
        ("FOLEY_MCP_TOKEN",),
        "foley: the bearer token(s) foley-mcp --http requires of clients "
        "(whitespace-separated, so a rotation can list the old and the new)",
        "",
        (),
    ),
}


def provider_key_env_vars() -> "tuple[str, ...]":
    """Every env var that holds a credential foley reads (the sources' keys, Anthropic's,
    and foley's own: the LLM endpoint's key and the MCP server's bearer tokens).

    The union of :func:`declared_keys`' rows, which derive from the same SSOT as
    :func:`check_requirements` (each source's ``config['auth']``), so a newly added
    paid source is covered automatically: the test suite scrubs exactly these so no
    test can spend money by accident.
    """
    return tuple(sorted({name for row in declared_keys() for name in row["env_vars"]}))


def declared_keys() -> "list[dict]":
    """The credentials foley reads, one row per key, for a setup tool to list.

    Exposed under the facade kit's ``ocracy.credentials.v1`` entry-point group
    (:data:`ocracy.kit.credentials.CREDENTIALS_ENTRY_POINT_GROUP`) and built with
    the kit's own :func:`~ocracy.kit.credentials.credential_rows`: ``provider``
    (the account), ``env_vars`` (the canonical name first, then every other name
    foley reads it under), ``unlocks`` and ``get_key_url``. Derived from the same
    SSOT as :func:`check_requirements` (each source's ``config['auth']``), so a
    newly added paid source is declared with no edit here. Reads no key.

    >>> rows = {r["env_vars"][0]: r for r in declared_keys()}
    >>> rows["ELEVENLABS_API_KEY"]["env_vars"]
    ['ELEVENLABS_API_KEY', 'ELEVEN_API_KEY']
    >>> rows["FAL_KEY"]["env_vars"]
    ['FAL_KEY', 'FAL_API_KEY']
    >>> rows["ANTHROPIC_API_KEY"]["provider"], rows["FAL_KEY"]["provider"]
    ('anthropic', 'fal')
    >>> rows["FOLEY_LLM_API_KEY"]["provider"], rows["FOLEY_MCP_TOKEN"]["provider"]
    ('foley-llm', 'foley-mcp')
    """
    from ocracy.kit.credentials import credential_rows

    from .sources.registry import SOURCE_REGISTRY, discover_sources

    discover_sources()
    provider_of = {_ANTHROPIC_KEY.name: "anthropic"}
    for name, entry in sorted(SOURCE_REGISTRY.items()):
        auth = entry["config"].get("auth") or {}
        if auth.get("env_var"):  # the account: a family's extra (fal), else the source
            provider_of.setdefault(auth["env_var"], auth.get("extra") or name)
    env_vars, guidance, unlocks = {}, {}, {}
    for req in build_requirements().values():
        if req.probe != "env":
            continue
        provider = provider_of.get(req.name, req.name.lower())
        names = [*_key_env_vars(req.name), *_EXTRA_KEY_ALIASES.get(req.name, ())]
        env_vars[provider] = list(dict.fromkeys(names))
        guidance[provider] = {"get_key_url": req.url}
        unlocks[provider] = f"foley: {req.purpose}"
    cost, also = {}, {}
    for provider, (names, purpose, price, needs) in _OWN_KEYS.items():  # no source's
        env_vars[provider] = list(names)
        unlocks[provider] = purpose
        if price:
            cost[provider] = price
        if needs:
            also[provider] = list(needs)
    return credential_rows(
        env_vars, guidance, unlocks=unlocks, cost=cost, also_requires=also
    )


def _available(req: Requirement) -> bool:
    """Whether ``req`` is satisfied, dispatching on its ``probe``."""
    return _PROBES.get(req.probe, _PROBES["binary"])(req.name)


def check_requirements(
    *, names: "tuple[str, ...] | None" = None, verbose: bool = False
) -> "dict[str, bool]":
    """Report which optional foley capabilities are available (``{name: is_available}``).

    Args:
        names: Which requirements to check (default: the full assembled set).
        verbose: If ``True``, print an actionable hint for each missing requirement.

    Returns:
        ``{requirement_name: available}``. Everything-absent is fine — foley degrades
        (deterministic fakes, offline mode, in-process DSP); the report just shows what
        each capability would unlock.
    """
    reqs = build_requirements()
    keys = names or tuple(reqs)
    status: "dict[str, bool]" = {}
    for key in keys:
        req = reqs[key]
        ok = _available(req)
        status[key] = ok
        if verbose and not ok:
            hint = _install_hint(req) if req.install else (req.url or "(set it)")
            print(f"[foley] optional: {req.name} — {req.purpose}\n    get it: {hint}")
    return status


def verify_and_setup(*, names: "tuple[str, ...] | None" = None) -> "dict[str, dict]":
    """Return a per-requirement status + guidance report (never runs an installer).

    Returns:
        ``{name: {'available', 'purpose', 'install', 'url', 'probe'}}``.
    """
    reqs = build_requirements()
    keys = names or tuple(reqs)
    report: "dict[str, dict]" = {}
    for key in keys:
        req = reqs[key]
        report[key] = {
            "available": _available(req),
            "purpose": req.purpose,
            "install": _install_hint(req) if req.install else "",
            "url": req.url,
            "probe": req.probe,
        }
    return report


def capability_report(*, runtime=None) -> dict:
    """A JSON-safe capability + posture snapshot for the CLI, docs, and the MCP tool.

    Groups requirements into ``keys`` (env), ``extras`` (importable), ``system``
    (binary), adds the current offline posture and the available source list, and
    lists ``degraded_tools`` — capabilities whose requirement is unmet.

    Args:
        runtime: A :class:`foley.runtime.RuntimeConfig` (default: the active one).

    Returns:
        ``{keys, extras, system, offline, sources, backends, llm, degraded_tools}`` — all
        JSON-safe. ``llm`` is the provider the SELECT rungs resolve to right now
        (see :func:`foley.agent.llm.resolve_llm`), or the reason it cannot resolve.
        ``backends`` is :func:`foley.ledger` (per-source capabilities + planned targets).
    """
    from .runtime import current_runtime
    from .sources.capabilities import ledger
    from .sources.registry import list_sources

    cfg = runtime or current_runtime()
    reqs = build_requirements()
    groups = {"env": {}, "importable": {}, "binary": {}}
    degraded: "list[str]" = []
    for name, req in reqs.items():
        ok = _available(req)
        groups.get(req.probe, groups["binary"])[name] = ok
        if not ok:
            degraded.append(name)
    return {
        "keys": groups["env"],
        "extras": groups["importable"],
        "system": groups["binary"],
        "offline": cfg.offline,
        "sources": list_sources(egress_allow=cfg.data_egress_allow),
        "backends": ledger(),
        "llm": _resolved_llm(),
        "degraded_tools": sorted(degraded),
    }


def _resolved_llm() -> str:
    """The SELECT LLM provider as it resolves now, or ``'error: …'`` (never raises)."""
    import warnings

    from .agent.llm import resolve_llm

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return resolve_llm()
    except Exception as exc:  # noqa: BLE001 - a status report must not raise
        return f"error: {exc}"
