# ContextOS-RoutineLedger

[![CI](https://github.com/LemieuxStrategicSolutions/ContextOS-RoutineLedger/actions/workflows/ci.yml/badge.svg)](https://github.com/LemieuxStrategicSolutions/ContextOS-RoutineLedger/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Two rules: no automation runs unless it's registered, and no registered automation gets to fail quietly.**

ContextOS-RoutineLedger is the automation-health layer of the ContextOS ecosystem. It's one file that lists every scheduled routine you run, plus a checker that compares that file against the runs that actually happened.

> **Alpha (v0.1):** registry validation and deterministic health checks against a run log. It schedules nothing, runs nothing, and kills nothing — it tells you the truth about what you already have.

## Why

Scheduled work hides. A task in a scheduler directory on one laptop, a cron entry on a server, a routine in one vendor's account — each is invisible from everywhere else you'd look. So the fleet has no inventory, and two things follow:

- **You can't answer "what is running right now?"** Which means at 3am, when something misbehaves, you have no kill-switch list.
- **Nothing tells you when a routine stops.** The loud failures you notice. The one that quietly stopped four weeks ago you find out about when you go looking for its output and it isn't there.

A registry alone rots into fiction. That's why `health` exists: it's the part that checks the file still describes reality.

## Five-minute demo

`examples/` is a registry with drift seeded on purpose:

```bash
routineledger validate examples/registry.md
routineledger list     examples/registry.md
routineledger health   examples/registry.md --runs examples/runs.jsonl --as-of 2030-06-01T12:00
```

```text
daily-capture-loop    [silent/error]        last ran 12.0h ago — about 48 missed cadences of every 15m.
                                            A routine nobody noticed stopping.
weekly-review-digest  [silent/error]        last ran 28.1d ago — about 4 missed cadences of every 1 week.
legacy-report-mailer  [zombie/error]        registered as retired but ran at 2030-05-20 — it is still live somewhere
link-checker          [failing/error]       has run 1 time(s), never successfully
orphan-backup-job     [unregistered/error]  ran but is not in the registry — an automation nobody declared
release-announcer     [failing/warning]     running but failing: last success was 27.0h ago, later runs failed
inbox-triage          [never-ran/warning]   registered as testing but has never run
```

## The registry

Markdown so a human reads it without tooling; YAML frontmatter so an agent parses it without a bespoke parser. The prose below the frontmatter is yours.

```yaml
---
routines:
  - id: daily-capture-loop
    purpose: Turn phone captures into today's note and reconcile the task list.
    owner: sam
    host: always-on-box
    state: live              # live | testing | paused | retired
    cadence: every 15m
    actions: [read, write, draft]
    run_log: runs.jsonl
    kill: "Disable the scheduled task; remove daily-loop/.processor.lock if one is held."

  - id: release-announcer
    purpose: Post release notes once a release is tagged.
    owner: sam
    host: ci
    state: live
    cadence: every 1 day
    actions: [read, publish]   # consequential -> must name who approved it
    approved_by: sam
    run_log: runs.jsonl
    kill: "Disable the workflow in CI settings."
---
```

`validate` enforces the parts people skip:

| Rule | Why |
|---|---|
| A **live** routine must name a `run_log` | A routine nobody can observe is indistinguishable from one that stopped months ago. |
| A **running** routine must document a `kill` | A kill switch you have to invent mid-incident isn't one. |
| A routine declaring **publish / send / spend / deploy / merge / delete / credentials** must name `approved_by` | If it can act outward while nobody's watching, a human's name is on it. |
| A **retired** routine must say `retired_on` | Otherwise you can't tell a zombie from a clean stop. |
| Ids are unique and kebab-case | The registry is an index; an ambiguous key isn't. |

## The health checks

Run against a JSONL run log — `{"routine": "...", "at": "<iso8601>", "ok": true}` — one line appended per run. Every finding is a routine, a fact, and a number. Nothing is inferred.

| Check | Finds |
|---|---|
| `silent` | Live routine whose last run is older than its cadence × grace. **The one that stopped and nobody noticed.** |
| `zombie` | Retired on paper, still running in reality. |
| `failing` | Never succeeded, or running-but-failing since its last success. |
| `unregistered` | Something ran that isn't in the registry at all. |
| `never-ran` | Registered as live/testing but has never run. |
| `cadence` | Cadence isn't an interval, so silence can't be detected — said out loud rather than passing silently. |

`--grace` (default 3) is how many cadences may elapse before silence is an error: one missed tick is noise, three in a row is a stopped routine. `--strict` fails on warnings too, `--json` writes findings for another tool.

Cadence is a plain interval (`every 15m`, `every 2 hours`, `every 1 week`) — deliberately not cron. Cron says when a job is *scheduled*; this only needs to know how long a gap is suspicious. A non-interval cadence is allowed and reported as uncheckable rather than silently skipped.

## Beyond routine health: the machine and the system

Routine health assumes two things it can't check itself: that the *host* is alive, and
that the *system* the routines maintain isn't drifting while every loop runs green. Both
have working patterns in `docs/`, distilled from a production deployment:

- [`docs/machine-heartbeats.md`](docs/machine-heartbeats.md) — a dedicated liveness beat
  per always-on machine (a side-effect log is not a heartbeat; a dead machine cannot
  report that it is dead).
- [`docs/nightly-invariants.md`](docs/nightly-invariants.md) — a nightly no-LLM audit of
  the system's own artifacts that escalates onto the owner's daily surface, plus the
  weekly review tier that proposes rule *diffs* instead of reports.

## Use it with ContextOS

```bash
routineledger validate AUTOMATIONS.md
routineledger health   AUTOMATIONS.md --runs .routines/runs.jsonl --strict
```

Have each routine append one line to the run log when it finishes, then run `health` on a schedule (register *that* in the registry too). It composes with [ContextOS-DailyLoop](https://github.com/LemieuxStrategicSolutions/ContextOS-DailyLoop) and [ContextOS-AgentRelay](https://github.com/LemieuxStrategicSolutions/ContextOS-AgentRelay) — both are exactly the kind of unattended loop that belongs in a registry — and requires neither.

## Install

Python 3.9+ and PyYAML 6.x.

```bash
python3 -m venv .venv && source .venv/bin/activate && python -m pip install .
```

## Privacy

Your registry and run log stay local. The CLI reads the paths you give it, makes no network calls, and runs no model. The bundled `examples/` are synthetic.

## License

MIT — see [`LICENSE`](LICENSE).
