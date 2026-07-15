"""Health: does the registry still describe reality?

A registry alone rots. These checks compare what you *declared* against what actually
ran, because the failure that hurts isn't the loud one — it's the routine that stopped
four weeks ago and nobody noticed, or the one still running that you retired on paper.

Every finding is deterministic: a routine, a fact, and a number. Nothing is inferred.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set

from .registry import Issue, Registry, Routine


ERROR = "error"
WARNING = "warning"


@dataclass(frozen=True)
class Finding:
    check: str
    severity: str
    routine: str
    message: str

    def render(self) -> str:
        return f"{self.routine}: [{self.check}/{self.severity}] {self.message}"

    def to_dict(self) -> Dict[str, str]:
        return {"check": self.check, "severity": self.severity, "routine": self.routine, "message": self.message}


# Cadence expressed as a plain interval. Deliberately not cron: a cron expression tells you
# when a job is *scheduled*, and this file only needs to know how long a gap is suspicious.
CADENCE_RE = re.compile(r"^every\s+(\d+)\s*(m|min|minute|minutes|h|hour|hours|d|day|days|w|week|weeks)$")
_UNIT_MINUTES = {
    "m": 1, "min": 1, "minute": 1, "minutes": 1,
    "h": 60, "hour": 60, "hours": 60,
    "d": 1440, "day": 1440, "days": 1440,
    "w": 10080, "week": 10080, "weeks": 10080,
}


def cadence_minutes(cadence: str) -> Optional[int]:
    """Parse `every 15m` / `every 2 hours` / `every 1 week` -> minutes. None if not an interval."""

    if not isinstance(cadence, str):
        return None
    match = CADENCE_RE.match(cadence.strip().lower())
    if not match:
        return None
    return int(match.group(1)) * _UNIT_MINUTES[match.group(2)]


@dataclass(frozen=True)
class Run:
    routine: str
    at: dt.datetime
    ok: bool


def load_runs(path: Path) -> tuple:
    """Read a JSONL run log: {"routine": "...", "at": "<iso8601>", "ok": true}."""

    runs: List[Run] = []
    issues: List[Issue] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], [Issue(path, "$", f"cannot read run log: {exc}")]

    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            issues.append(Issue(path, f"line {line_no}", "invalid JSON in run log"))
            continue
        if not isinstance(data, dict) or "routine" not in data or "at" not in data:
            issues.append(Issue(path, f"line {line_no}", "each run needs at least `routine` and `at`"))
            continue
        stamp = _parse_dt(data["at"])
        if stamp is None:
            issues.append(Issue(path, f"line {line_no}", f"unparseable timestamp: {data['at']!r}"))
            continue
        runs.append(Run(routine=str(data["routine"]), at=stamp, ok=bool(data.get("ok", True))))
    return runs, issues


def _parse_dt(value: str) -> Optional[dt.datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = dt.datetime.fromisoformat(text[:10])
        except ValueError:
            return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _last(runs: Sequence[Run], routine: str, ok_only: bool = False) -> Optional[Run]:
    candidates = [r for r in runs if r.routine == routine and (r.ok or not ok_only)]
    return max(candidates, key=lambda r: r.at) if candidates else None


def check_health(
    registry: Registry,
    runs: Sequence[Run],
    as_of: dt.datetime,
    grace_factor: float = 3.0,
) -> List[Finding]:
    """Compare the registry against the runs that actually happened.

    `grace_factor` is how many cadences may elapse before silence counts as a failure —
    one missed tick is noise, three in a row is a stopped routine.
    """

    findings: List[Finding] = []
    known: Set[str] = set()

    for routine in registry.routines:
        rid = routine.routine_id
        if not rid:
            continue
        known.add(rid)
        state = routine.state
        last_any = _last(runs, rid)
        last_ok = _last(runs, rid, ok_only=True)

        if state == "retired":
            # The dangerous direction: paper says retired, machine says otherwise.
            if last_any is not None:
                retired_on = _parse_dt(str(routine.data.get("retired_on", "")))
                if retired_on is None or last_any.at > retired_on:
                    findings.append(
                        Finding("zombie", ERROR, rid,
                                f"registered as retired but ran at {last_any.at.isoformat()} — "
                                "it is still live somewhere")
                    )
            continue

        if state not in ("live", "testing"):
            continue

        if last_any is None:
            findings.append(
                Finding("never-ran", WARNING, rid, f"registered as {state} but has never run")
            )
            continue

        minutes = cadence_minutes(str(routine.data.get("cadence", "")))
        if minutes is None:
            findings.append(
                Finding("cadence", WARNING, rid,
                        f"cadence {routine.data.get('cadence')!r} is not an interval, so silence cannot be detected")
            )
        else:
            gap = (as_of - last_any.at).total_seconds() / 60.0
            if gap > minutes * grace_factor:
                missed = int(gap // minutes)
                findings.append(
                    Finding("silent", ERROR, rid,
                            f"last ran {_ago(gap)} ago — about {missed} missed cadences of "
                            f"{routine.data.get('cadence')}. A routine nobody noticed stopping.")
                )

        # Ran, but never successfully: the loudest-looking healthy routine there is.
        if last_ok is None:
            findings.append(
                Finding("failing", ERROR, rid, f"has run {sum(1 for r in runs if r.routine == rid)} time(s), never successfully")
            )
        elif last_any.at > last_ok.at:
            gap = (as_of - last_ok.at).total_seconds() / 60.0
            findings.append(
                Finding("failing", WARNING, rid,
                        f"running but failing: last success was {_ago(gap)} ago, later runs failed")
            )

    # The other direction: something is running that nobody declared.
    for routine_name in sorted({r.routine for r in runs} - known):
        findings.append(
            Finding("unregistered", ERROR, routine_name,
                    "ran but is not in the registry — an automation nobody declared")
        )

    return sorted(findings, key=lambda f: (f.routine, f.check))


def _ago(minutes: float) -> str:
    if minutes < 90:
        return f"{int(minutes)}m"
    if minutes < 60 * 48:
        return f"{minutes / 60:.1f}h"
    return f"{minutes / 1440:.1f}d"
