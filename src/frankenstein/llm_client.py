"""OpenAI-compatible LLM client targeting Nebius Token Factory.

Python standard library only.

Modes:
    mock   -- default; deterministic, offline, no key required.
    replay -- offline; parses ``fixtures/replay_plan.json`` exactly like a
              live chat/completions response.
    live   -- network; requires BOTH ``mode="live"`` AND ``live=True`` and a
              key in the ``NEBIUS_API_KEY`` environment variable. There is
              deliberately no fallback to any third-party router/provider.

Configuration (environment):
    NEBIUS_BASE_URL  default ``https://api.tokenfactory.nebius.com/v1/``
    NEBIUS_API_KEY   secret; read from env only, never logged, never put in
                     repr/exceptions/results.
    NEBIUS_MODEL     configurable model name (see DEFAULT_MODEL below).

Live behaviour is intentionally *not* verified by the offline test-suite:
without a key in protected storage/env, live checks are skipped, not faked.
"""

from __future__ import annotations

import copy
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
# Configurable via NEBIUS_MODEL. This default is a reasonable Token Factory
# style model identifier; availability must be confirmed in a manual live
# check with a real key (offline tests never contact the provider).
DEFAULT_MODEL = "meta-llama/Llama-3.3-70B-Instruct"

_ARCHES = ("x86_64", "aarch64", "armv7")
_MODULE_ACTIONS = ("include", "exclude")
_WRITE_TARGETS = ("none", "usb-user-selected")


class LiveNotConfigured(RuntimeError):
    """Live mode was requested without the explicit flag and/or API key."""


class LiveRequestError(RuntimeError):
    """Live request failed. Message never contains the key or response body."""


class SpecParseError(ValueError):
    """Model output is not a valid specification (fields/types/enums)."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_obj(value: Any, path: str, required: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        raise SpecParseError(f"{path}: expected object")
    missing = [k for k in required if k not in value]
    if missing:
        raise SpecParseError(f"{path}: missing fields {missing}")
    extra = [k for k in value if k not in required]
    if extra:
        raise SpecParseError(f"{path}: unexpected fields {extra}")
    return value


def _require_str(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SpecParseError(f"{path}: expected non-empty string")
    return value


def _require_str_list(value: Any, path: str) -> list:
    if not isinstance(value, list) or any(
        not isinstance(v, str) or not v.strip() for v in value
    ):
        raise SpecParseError(f"{path}: expected list of non-empty strings")
    if len(set(value)) != len(value):
        raise SpecParseError(f"{path}: duplicate entries")
    return value


def _require_int(value: Any, path: str, minimum: int) -> int:
    if not _is_int(value) or value < minimum:
        raise SpecParseError(f"{path}: expected integer >= {minimum}")
    return value


def validate_spec(spec: Any) -> dict:
    """Client-level validation: required fields, types and enums.

    Mirrors ``schema/spec.schema.json``. Deep/semantic validation is the
    Rust validator's job. Returns a deep copy on success.
    """
    _require_obj(
        spec,
        "spec",
        ("schema_version", "device", "goal", "base", "modules",
         "services", "packages", "limits", "risk"),
    )
    if spec["schema_version"] != 1 or not _is_int(spec["schema_version"]):
        raise SpecParseError("spec.schema_version: expected 1")

    device = _require_obj(spec["device"], "spec.device",
                          ("name", "arch", "ram_mb", "storage_mb"))
    _require_str(device["name"], "spec.device.name")
    if device["arch"] not in _ARCHES:
        raise SpecParseError(f"spec.device.arch: expected one of {_ARCHES}")
    _require_int(device["ram_mb"], "spec.device.ram_mb", 64)
    _require_int(device["storage_mb"], "spec.device.storage_mb", 128)

    goal = _require_obj(spec["goal"], "spec.goal", ("summary", "priorities"))
    _require_str(goal["summary"], "spec.goal.summary")
    _require_str_list(goal["priorities"], "spec.goal.priorities")

    base = _require_obj(spec["base"], "spec.base",
                        ("name", "source_url", "license"))
    _require_str(base["name"], "spec.base.name")
    url = _require_str(base["source_url"], "spec.base.source_url")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username:
        raise SpecParseError("spec.base.source_url: expected plain https URL")
    _require_str(base["license"], "spec.base.license")

    if not isinstance(spec["modules"], list):
        raise SpecParseError("spec.modules: expected list")
    for i, module in enumerate(spec["modules"]):
        path = f"spec.modules[{i}]"
        _require_obj(module, path, ("name", "action", "reason"))
        _require_str(module["name"], f"{path}.name")
        if module["action"] not in _MODULE_ACTIONS:
            raise SpecParseError(
                f"{path}.action: expected one of {_MODULE_ACTIONS}")
        _require_str(module["reason"], f"{path}.reason")

    _require_str_list(spec["services"], "spec.services")
    _require_str_list(spec["packages"], "spec.packages")

    limits = _require_obj(spec["limits"], "spec.limits",
                          ("image_max_mb", "build_timeout_s"))
    _require_int(limits["image_max_mb"], "spec.limits.image_max_mb", 16)
    _require_int(limits["build_timeout_s"], "spec.limits.build_timeout_s", 1)

    risk = _require_obj(spec["risk"], "spec.risk",
                        ("brick_acknowledged", "write_target"))
    if not isinstance(risk["brick_acknowledged"], bool):
        raise SpecParseError("spec.risk.brick_acknowledged: expected boolean")
    if risk["write_target"] not in _WRITE_TARGETS:
        raise SpecParseError(
            f"spec.risk.write_target: expected one of {_WRITE_TARGETS}")

    return copy.deepcopy(spec)


def _parse_chat_completion(payload: Any) -> dict:
    """Extract and validate the spec from a chat/completions payload."""
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise SpecParseError(
            "response: missing choices[0].message.content") from exc
    if not isinstance(content, str):
        raise SpecParseError("response: message content is not a string")
    try:
        spec = json.loads(content)
    except json.JSONDecodeError as exc:
        raise SpecParseError("response: message content is not JSON") from exc
    return validate_spec(spec)


def _default_fixtures_dir() -> Path:
    # src/frankenstein/llm_client.py -> project root is two levels up.
    return Path(__file__).resolve().parents[2] / "fixtures"


class LLMClient:
    """Single OpenAI-compatible client; target provider: Nebius Token Factory.

    Args:
        mode: ``"mock"`` (default), ``"replay"`` or ``"live"``.
        live: explicit opt-in flag; required in addition to ``mode="live"``
            before any network call is made.
        base_url/model/api_key: explicit overrides; by default read from
            ``NEBIUS_BASE_URL`` / ``NEBIUS_MODEL`` / ``NEBIUS_API_KEY``.
            Prefer env for the key so it never lands in code or files.
        fixtures_dir: directory holding ``replay_plan.json`` (replay mode).
        timeout_s: live HTTP timeout.
    """

    def __init__(
        self,
        mode: str = "mock",
        *,
        live: bool = False,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        fixtures_dir: str | Path | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        if mode not in ("mock", "replay", "live"):
            raise ValueError(f"unknown mode: {mode!r} "
                             "(expected 'mock', 'replay' or 'live')")
        self.mode = mode
        self.live = bool(live)
        self.base_url = (base_url or os.environ.get("NEBIUS_BASE_URL")
                         or DEFAULT_BASE_URL).rstrip("/") + "/"
        parsed = urllib.parse.urlparse(self.base_url)
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise ValueError("NEBIUS_BASE_URL: expected http(s) URL")
        if parsed.username or parsed.password:
            raise ValueError(
                "NEBIUS_BASE_URL: credentials in URL are not allowed")
        self.model = model or os.environ.get("NEBIUS_MODEL") or DEFAULT_MODEL
        self._api_key = api_key if api_key is not None else os.environ.get(
            "NEBIUS_API_KEY")
        self.fixtures_dir = (Path(fixtures_dir) if fixtures_dir is not None
                             else _default_fixtures_dir())
        self.timeout_s = timeout_s

    def __repr__(self) -> str:  # never include the key
        return (f"LLMClient(mode={self.mode!r}, live={self.live!r}, "
                f"base_url={self.base_url!r}, model={self.model!r}, "
                f"api_key_set={bool(self._api_key)!r})")

    # -- public API -----------------------------------------------------

    def plan_spec(self, device_description: str, goal: str) -> dict:
        """Return a build specification dict matching spec.schema.json."""
        if not isinstance(device_description, str) \
                or not device_description.strip():
            raise ValueError("device_description: expected non-empty string")
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("goal: expected non-empty string")
        if self.mode == "mock":
            return validate_spec(self._mock_spec(device_description, goal))
        if self.mode == "replay":
            return self._replay_spec()
        return self._live_spec(device_description, goal)

    # -- modes ----------------------------------------------------------

    @staticmethod
    def _mock_spec(device_description: str, goal: str) -> dict:
        # Deterministic and offline. Device facts are placeholders for the
        # skeleton, not a claim about the described hardware.
        return {
            "schema_version": 1,
            "device": {
                "name": "generic-device",
                "arch": "x86_64",
                "ram_mb": 2048,
                "storage_mb": 8192,
            },
            "goal": {
                "summary": goal.strip(),
                "priorities": ["boot-reliability", "small-image"],
            },
            "base": {
                "name": "Buildroot",
                "source_url": "https://buildroot.org/",
                "license": "GPL-2.0",
            },
            "modules": [
                {"name": "e1000e", "action": "include",
                 "reason": "Wired Ethernet support (mock placeholder)"},
                {"name": "bluetooth", "action": "exclude",
                 "reason": "Not required for the stated goal (mock)"},
            ],
            "services": ["ssh"],
            "packages": ["openssh-server", "ca-certificates"],
            "limits": {"image_max_mb": 1024, "build_timeout_s": 1800},
            "risk": {"brick_acknowledged": False, "write_target": "none"},
        }

    def _replay_spec(self) -> dict:
        path = self.fixtures_dir / "replay_plan.json"
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SpecParseError(f"replay fixture unreadable: {path}") from exc
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SpecParseError("replay fixture is not valid JSON") from exc
        return _parse_chat_completion(payload)

    def _live_spec(self, device_description: str, goal: str) -> dict:
        if not self.live:
            raise LiveNotConfigured(
                "live mode requires the explicit live=True flag; "
                "refusing to contact the provider")
        if not self._api_key:
            raise LiveNotConfigured(
                "NEBIUS_API_KEY is not set in the environment/protected "
                "storage; live check skipped (no fallback provider)")
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": (
                    "You plan minimal Linux images. Reply with ONLY a JSON "
                    "object matching this schema (no markdown, no prose): "
                    "schema_version=1; device{name,arch in "
                    "x86_64|aarch64|armv7,ram_mb int,storage_mb int}; "
                    "goal{summary,priorities[]}; base{name,source_url https,"
                    "license}; modules[{name,action include|exclude,reason}]; "
                    "services[]; packages[]; limits{image_max_mb int,"
                    "build_timeout_s int}; risk{brick_acknowledged bool,"
                    "write_target none|usb-user-selected}. "
                    "Default risk.write_target to 'none'.")},
                {"role": "user", "content": (
                    f"Device: {device_description}\nGoal: {goal}")},
            ],
        }
        request = urllib.request.Request(
            self.base_url + "chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request,
                                        timeout=self.timeout_s) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            # Do not read/echo the body: it is untrusted and not needed.
            raise LiveRequestError(
                f"Nebius Token Factory request failed: HTTP {exc.code}"
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LiveRequestError(
                "Nebius Token Factory request failed: "
                f"{type(exc).__name__}") from None
        try:
            payload_out = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SpecParseError("live response is not valid JSON") from exc
        return _parse_chat_completion(payload_out)


__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "LLMClient",
    "LiveNotConfigured",
    "LiveRequestError",
    "SpecParseError",
    "validate_spec",
]
