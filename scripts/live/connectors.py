"""Trusted product adapters and policy checks shared by live and resumed research.

Python adapters are installed by a launcher, never by a manifest, browser or model.
They receive a pinned target and typed arguments, never the application's settings.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .history import utc

NAME = re.compile(r"[a-z][a-z0-9_]{0,47}")
RESERVED = {"read_match", "search_sources", "search_memory", "all", "session", "memory"}
KINDS = {"inspect", "database", "diagnostic", "experiment", "image"}


class Unavailable(Exception):
    """Only operator-safe explanations belong here. No transport details or secrets."""


@dataclass(frozen=True)
class SourcePage:
    """One explicitly enabled, ephemeral source image and its trusted locator."""

    png: bytes
    metadata: dict
    question: str


@dataclass(frozen=True)
class Capability:
    label: str
    description: str
    default: bool = False
    disabled: str = ""


@dataclass(frozen=True)
class Tool:
    name: str
    group: str
    description: str
    fields: dict[str, dict] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    kind: str = "inspect"
    needs_target: bool = True
    cost: str = ""
    required_scope: str = ""

    def definition(self):
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": self.fields,
                "required": list(self.required),
            },
        }

    def validate(self, args):
        if (
            not isinstance(args, dict)
            or set(args) - self.fields.keys()
            or not set(self.required) <= args.keys()
        ):
            raise Unavailable("Missing or unexpected parameters.")
        for key, value in args.items():
            schema = self.fields[key]
            if schema.get("type") == "integer":
                valid = type(value) is int and schema.get("minimum", 0) <= value <= schema.get(
                    "maximum", 2**53 - 1
                )
            elif schema.get("type") == "boolean":
                valid = type(value) is bool
            else:
                valid = (
                    isinstance(value, str)
                    and schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 300)
                    and "\x00" not in value
                    and ("pattern" not in schema or re.fullmatch(schema["pattern"], value))
                )
            if not valid or ("enum" in schema and value not in schema["enum"]):
                raise Unavailable(f"Invalid parameter {key}.")


@dataclass
class Operation:
    """A stable ID exists before any change, including the first submitted request."""

    id: str
    target: dict
    directory: Path
    current: Callable[[], bool]
    emit: Callable[..., None]

    def check(self):
        if not self.current():
            raise Unavailable("Investigation stopped.")

    def activity(self, action, summary, **detail):
        self.check()
        self.emit(action, summary, **detail)


class Connector:
    """Implement one instance per authorized environment. No ambient write capability."""

    id = ""
    label = ""
    environment = ""
    guidance = ""
    capabilities: dict[str, Capability] = {}
    tools: tuple[Tool, ...] = ()
    default = False
    offline = False
    allows_experiments = False
    require_identity = False
    demo = False
    demo_group = ""
    target_hint = "Record ID or URL"
    models: tuple[str, ...] = ("local", "anthropic", "openai", "gemini")

    def public(self):
        return {
            "id": self.id,
            "label": self.label,
            "environment": self.environment,
            "default": self.default,
            "offline": self.offline,
            "models": self.models,
            "demo": self.demo,
            "demo_group": self.demo_group,
            "target_hint": self.target_hint,
            "capabilities": {
                key: {
                    "label": value.label,
                    "description": value.description,
                    "default": value.default,
                    "disabled": value.disabled,
                    "active": any(t.group == key and t.kind == "experiment" for t in self.tools),
                    "image": any(t.group == key and t.kind == "image" for t in self.tools),
                }
                for key, value in self.capabilities.items()
            },
        }

    def bind(self, location: str) -> dict:
        if location:
            raise Unavailable("This environment does not accept a record ID.")
        return {}

    async def inspect(self, tool: str, args: dict, target: dict) -> dict:
        raise Unavailable("This operation is unavailable.")

    async def snapshot(self, target: dict, groups: list[str]) -> dict:
        """Return small comparable facts. The coordinator logs each call."""
        return {}

    def plan(self, tool: str, args: dict, target: dict) -> str:
        raise Unavailable("No isolation plan is available.")

    async def experiment(self, tool: str, args: dict, operation: Operation) -> dict:
        raise Unavailable("No isolated experiment is available.")

    async def reconcile(self, operation: Operation) -> dict:
        """Read only. status = completed, failed, running or unknown. Never resubmit."""
        return {"status": "unknown"}

    async def cleanup(self, operation: Operation) -> bool:
        """Return True only after confirming owned resources no longer exist."""
        return False

    async def open_demo(self, target: dict, update):
        raise Unavailable("Demo browser unavailable.")


def register(workspace):
    path = getattr(workspace.args, "connector", None)
    if not path:
        return {}
    if not workspace.manifest:
        raise ValueError("A connector needs an explicit private product manifest.")
    path = Path(path).expanduser().resolve(strict=True)
    name = "_product_" + workspace.directory.name
    spec = importlib.util.spec_from_file_location(name, path)
    if not spec or not spec.loader:
        raise ValueError("Choose a trusted Python connector.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    adapters = {}
    for adapter in module.connectors(workspace.manifest, workspace.config.product):
        if (
            not isinstance(adapter, Connector)
            or not NAME.fullmatch(adapter.id)
            or adapter.id in adapters
        ):
            raise ValueError("Invalid or duplicate environment.")
        groups = adapter.capabilities
        if not groups or not all(NAME.fullmatch(k) for k in groups):
            raise ValueError("Invalid connector capabilities.")
        names = set(RESERVED)
        for tool in adapter.tools:
            if (
                not NAME.fullmatch(tool.name)
                or tool.name in names
                or tool.group not in groups
                or tool.kind not in KINDS
            ):
                raise ValueError("Invalid or duplicate research tool.")
            if tool.kind == "experiment" and not adapter.allows_experiments:
                raise ValueError("An experiment requires an explicitly isolated adapter.")
            names.add(tool.name)
        adapters[adapter.id] = adapter
    return adapters


def normalize_settings(workspace, data, provider: str, text: str):
    """Untrusted UI choices can narrow the installed adapter's permissions only."""
    if not isinstance(data, dict):
        raise ValueError("Check investigation settings.")
    env = data.get("environment", "")
    groups = data.get("groups", [])
    location = data.get("location", "")
    adapter = workspace.connectors.get(env) if isinstance(env, str) else None
    if not isinstance(groups, list) or not all(isinstance(s, str) for s in groups):
        raise ValueError("Unknown source selection.")
    if not isinstance(location, str) or len(location) > 1024:
        raise ValueError("Choose a record ID or URL.")
    if env or groups or location:
        if not adapter:
            raise ValueError("Choose a configured environment.")
        if provider == "local" and not adapter.offline:
            raise ValueError("Local walkthroughs cannot connect to a remote environment.")
        if not {provider, text}.issubset(adapter.models):
            raise ValueError("This environment does not allow the selected providers.")
        if any(s not in adapter.capabilities or adapter.capabilities[s].disabled for s in groups):
            raise ValueError("An unavailable capability was selected.")
        try:
            target = adapter.bind(location.strip())
        except Unavailable as exc:
            raise ValueError(str(exc)) from None
    else:
        target = {}
    if not groups:
        # An empty selection never contributes an environment or pinned identifier.
        env, target = "", {}

    def integer(key, default, start, end):
        value = data.get(key, default)
        if type(value) is not int or not start <= value <= end:
            raise ValueError(f"{key} must be between {start} and {end}.")
        return value

    return {
        "environment": env,
        "groups": list(dict.fromkeys(groups)),
        "location": target.get("location", ""),
        "target": target,
        "automatic": data.get("automatic", True) is True,
        "memory": data.get("memory") is True,
        "notify": data.get("notify") is True,
        "minutes": integer("minutes", 20, 1, 180),
        "requests": integer("requests", 40, 1, 300),
        "experiments": integer("experiments", 3, 0, 20),
    }


def limited(data: Any, limit=5000) -> str:
    """Adapters must filter credentials before returning any result."""
    text = json.dumps(data, ensure_ascii=False, allow_nan=False)
    return text if len(text) <= limit else text[:limit] + " … [excerpt truncated]"


def evidence(source, content, scope, *, heading="", stamp=None):
    return {
        "source": source,
        "heading": heading or scope,
        "scope": scope,
        "lines": "",
        "modified_date": stamp or utc(),
        "archived": False,
        "excerpt": limited(content),
    }
