"""The registry: every scheduled automation, declared in one file.

The rule this enforces: **an automation is registered before it runs, or it doesn't run.**

Scheduled work tends to live machine-local — a scheduler directory on one laptop, a cron
entry on a server, a routine in one vendor's account. Each is invisible to every other
place you look, so the fleet has no inventory. The registry is that inventory, and it is
also your kill-switch list at 3am.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import yaml

from .schema import SchemaValidator


ROUTINE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# A routine that can take an outward action unattended is the one that needs a human's
# name on it. These mirror the hard-approval list every governed system converges on.
CONSEQUENTIAL_ACTIONS = {"publish", "send", "spend", "deploy", "merge", "delete", "credentials"}


@dataclass(frozen=True)
class Issue:
    path: Path
    location: str
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.location}: {self.message}"


@dataclass
class Routine:
    data: Dict[str, Any]
    path: Path

    @property
    def routine_id(self) -> str:
        value = self.data.get("id")
        return value if isinstance(value, str) else ""

    @property
    def state(self) -> str:
        return self.data.get("state", "")

    @property
    def actions(self) -> List[str]:
        return list(self.data.get("actions") or [])


@dataclass
class Registry:
    path: Path
    routines: List[Routine] = field(default_factory=list)


def _normalize(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def load_registry(path: Path) -> Tuple[Registry, List[Issue]]:
    """Parse a registry: a Markdown file whose YAML frontmatter holds `routines:`.

    Markdown so a human reads it without tooling; frontmatter so an agent parses it without
    a bespoke parser. The prose below the frontmatter is yours.
    """

    issues: List[Issue] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return Registry(path=path), [Issue(path, "$", f"cannot read registry: {exc}")]

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return Registry(path=path), [Issue(path, "$", "missing YAML frontmatter")]
    try:
        closing = next(i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration:
        return Registry(path=path), [Issue(path, "$", "frontmatter is not closed with ---")]

    try:
        meta = yaml.safe_load("\n".join(lines[1:closing]))
    except yaml.YAMLError as exc:
        return Registry(path=path), [Issue(path, "$", f"invalid YAML: {exc}")]
    if not isinstance(meta, dict):
        return Registry(path=path), [Issue(path, "$", "frontmatter must be a mapping")]

    raw = meta.get("routines")
    if not isinstance(raw, list):
        return Registry(path=path), [Issue(path, "$.routines", "registry must define a list of routines")]

    registry = Registry(path=path)
    for entry in raw:
        if not isinstance(entry, dict):
            issues.append(Issue(path, "$.routines[]", "each routine must be a mapping"))
            continue
        registry.routines.append(Routine(data=_normalize(entry), path=path))
    return registry, issues


def validate_registry(registry: Registry, validator: SchemaValidator) -> List[Issue]:
    issues: List[Issue] = []
    seen: Dict[str, Routine] = {}

    for routine in registry.routines:
        rid = routine.routine_id or "(unnamed)"
        loc = f"$.routines[{rid}]"

        for location, message in validator.validate(routine.data):
            issues.append(Issue(registry.path, f"{loc}{location.lstrip('$')}", message))
        if not routine.routine_id:
            continue
        if not ROUTINE_ID_RE.match(routine.routine_id):
            issues.append(Issue(registry.path, f"{loc}.id", "id must be lowercase kebab-case"))
        if routine.routine_id in seen:
            issues.append(Issue(registry.path, f"{loc}.id", f"duplicate routine id: {routine.routine_id}"))
            continue
        seen[routine.routine_id] = routine

        data = routine.data

        # A live routine needs somewhere its runs are recorded. A routine nobody can observe
        # is indistinguishable from one that silently stopped months ago.
        if data.get("state") == "live" and not data.get("run_log"):
            issues.append(
                Issue(registry.path, f"{loc}.run_log", "a live routine must name where its runs are recorded")
            )

        # A routine that can act outward unattended must name the human who owns that.
        risky = sorted(set(routine.actions) & CONSEQUENTIAL_ACTIONS)
        if risky and not data.get("approved_by"):
            issues.append(
                Issue(
                    registry.path,
                    f"{loc}.approved_by",
                    f"declares consequential action(s) {risky} and must name the human who approved them",
                )
            )

        # A kill switch you have to invent mid-incident is not a kill switch.
        if data.get("state") in ("live", "testing") and not data.get("kill"):
            issues.append(
                Issue(registry.path, f"{loc}.kill", "a running routine must document how to stop it")
            )

        if data.get("state") == "retired" and not data.get("retired_on"):
            issues.append(Issue(registry.path, f"{loc}.retired_on", "a retired routine must say when"))

    return issues
