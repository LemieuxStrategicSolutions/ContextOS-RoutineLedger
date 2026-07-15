from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path
from typing import List, Optional, Sequence

from .health import ERROR, WARNING, check_health, load_runs
from .registry import Issue, load_registry, validate_registry
from .schema import SchemaValidator, load_schema


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _schema_path() -> Path:
    candidates = (
        PROJECT_ROOT / "schema" / "routine.schema.json",
        Path(sys.prefix) / "share" / "contextos-routineledger" / "routine.schema.json",
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _iso_dt(value: str) -> dt.datetime:
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = dt.datetime.fromisoformat(text[:10])
        except ValueError as exc:
            raise argparse.ArgumentTypeError("expected an ISO date or timestamp") from exc
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="routineledger")
    parser.add_argument("--schema", type=Path, default=None)
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="validate the registry itself")
    validate.add_argument("registry", type=Path)

    health = subparsers.add_parser("health", help="check the registry against the runs that happened")
    health.add_argument("registry", type=Path)
    health.add_argument("--runs", type=Path, required=True, help="JSONL run log")
    health.add_argument("--as-of", type=_iso_dt, default=dt.datetime.now())
    health.add_argument("--grace", type=float, default=3.0, help="missed cadences tolerated before silence is an error")
    health.add_argument("--json", dest="json_path", type=Path, default=None)
    health.add_argument("--strict", action="store_true", help="treat warnings as failures")
    health.add_argument("--expect-findings", action="store_true", help="invert exit for a known-drifted fixture")

    listing = subparsers.add_parser("list", help="print the registry as a table")
    listing.add_argument("registry", type=Path)
    listing.add_argument("--state", default=None, help="filter by state")
    return parser


def _report(issues: Sequence[Issue], label: str) -> int:
    if issues:
        for issue in issues:
            print(issue.render(), file=sys.stderr)
        print(f"{label} failed: {len(issues)} issue(s)", file=sys.stderr)
        return 1
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        validator = SchemaValidator(load_schema(args.schema or _schema_path()))
        registry, issues = load_registry(args.registry)
        if issues:
            return _report(issues, "registry")
        issues = validate_registry(registry, validator)

        if args.command == "validate":
            if _report(issues, "validation"):
                return 1
            print(f"validation passed: {len(registry.routines)} routine(s) registered")
            return 0

        if args.command == "list":
            rows = [r for r in registry.routines if args.state in (None, r.state)]
            width = max((len(r.routine_id) for r in rows), default=2)
            for routine in rows:
                risky = ",".join(routine.actions) or "-"
                print(f"{routine.routine_id:<{width}}  {routine.state:<8}  {str(routine.data.get('cadence','')):<14}  "
                      f"{str(routine.data.get('host','')):<16}  {risky}")
            print(f"\n{len(rows)} routine(s)")
            return 0

        # health
        if issues:
            return _report(issues, "registry validation (fix the registry before trusting health)")
        runs, run_issues = load_runs(args.runs)
        if run_issues:
            return _report(run_issues, "run log")
        findings = check_health(registry, runs, args.as_of, args.grace)
    except (OSError, ValueError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 2

    for finding in findings:
        stream = sys.stderr if finding.severity == ERROR else sys.stdout
        print(finding.render(), file=stream)

    if args.json_path is not None:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(json.dumps([f.to_dict() for f in findings], indent=2) + "\n", encoding="utf-8")

    counts = Counter(f.severity for f in findings)
    errors, warnings = counts[ERROR], counts[WARNING]
    summary = (f"health: {len(registry.routines)} routine(s), "
               f"{errors} error(s), {warnings} warning(s) as of {args.as_of.isoformat(sep=' ', timespec='minutes')}")

    if args.expect_findings:
        print(summary)
        if not findings:
            print("expected findings in this fixture, found none", file=sys.stderr)
            return 1
        return 0
    if errors or (args.strict and warnings):
        print(summary, file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
