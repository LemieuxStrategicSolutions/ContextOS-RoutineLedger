# Nightly invariants: auditing the system, not the routines

`health` catches a routine that stopped. This pattern catches the subtler failure: **every
routine runs green while the system drifts.** In the production deployment this pattern
comes from, a process header sat two weeks stale, a daily surface carried items alongside
the corrections that superseded them, and a memory export quietly aged out — all while
every individual loop reported success, because each loop's contract covered its own
output and *no loop's contract covered the system itself*.

The fix is a two-tier audit:

| Tier | What | Runs | Output |
|---|---|---|---|
| **1 — invariants** | Deterministic checks on the system's *artifacts* | Nightly, hosted CI, no LLM, ~zero cost | Committed report + an escalation onto the owner's daily surface |
| **2 — review** | An adversarial LLM pass over the week's surfaces, diffs, and closure record: *"what did this system get wrong, and which rule should change?"* | Weekly | A **proposed diff to a rule file** the owner approves or rejects — not a report |

Tier 1 makes drift visible within a day. Tier 2 is the learning loop: approved diffs land
in the correction corpus every agent reads, so the same mistake isn't re-made per machine
or per model.

## Writing invariants

An invariant is one testable sentence about an artifact, encoding a failure you have
actually seen. Examples from production (adapt freely):

- **I1 — no near-duplicate surface lines.** Two items on the daily surface whose *titles*
  share ≥0.4 Jaccard word overlap → one probably supersedes the other. Compare titles,
  not full lines — rationale text dilutes real duplicates below any threshold.
- **I2 — process headers are current.** The sprint/week header in the task ledger names
  the current week. (The check that catches "the weekly loop closes sprints but nothing
  opens them.")
- **I3 — memory exports are fresh.** The repo-side memory export is < 7 days old
  (`git log -1 --format=%ct -- <path>`).
- **I4 — heartbeats are alive.** Every `heartbeat/*.log` last line is < 3 cycles old
  (see [`machine-heartbeats.md`](machine-heartbeats.md)).
- **I5 — no stranded captures.** No file sits unprocessed in the capture inbox older
  than ~2h — the event trigger missed it and the backstop hasn't caught it.

Three rules of craft:

1. **Deterministic only.** Plain code, no model calls — the check must mean the same
   thing every night and cost nothing. If it needs judgment, it belongs in tier 2.
2. **Escalate to the surface the owner reads, dated.** A red X on a CI dashboard nobody
   watches at 6am is a report; a dated line on the owner's daily board is an escalation.
   Exit 0 either way — the escalation *is* the failure signal.
3. **Each invariant names the incident that created it.** Checks accreted from real
   failures stay honest; checks written speculatively rot into noise.

## Skeleton

```python
#!/usr/bin/env python3
"""check_invariants.py — nightly, from hosted CI. Exit 0 always; escalation is the output."""
import re, subprocess
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
violations = []

def last_commit_age_days(path):
    out = subprocess.run(["git", "log", "-1", "--format=%ct", "--", path],
                         cwd=REPO, capture_output=True, text=True).stdout.strip()
    return (datetime.now(timezone.utc)
            - datetime.fromtimestamp(int(out), timezone.utc)).days if out else None

# I3 — memory export freshness
age = last_commit_age_days("memory/export.jsonl")
if age is not None and age > 7:
    violations.append(f"I3 memory export {age}d stale (>7d)")

# ... I1/I2/I4/I5 in the same shape: read artifact → test sentence → append violation

Path("invariants/last-report.md").write_text(
    "\n".join(f"- ❌ {v}" for v in violations) or "- ✅ all invariants hold")
if violations:   # the CI step turns this line into a capture/nudge on the daily surface
    print("NUDGE:⚙️ Invariants: " + " · ".join(v.split(" ")[0] for v in violations))
```

CI wiring: checkout with full history (commit-age checks need it) → run the script →
commit the report; if the script printed a `NUDGE:` line, also write it into the capture
inbox so the normal capture pipeline folds it onto the owner's surface. Watch for one
platform quirk: CI-token-authored commits usually *don't* re-trigger push workflows —
which conveniently means the report commit can't loop, but also means the nudge waits for
the pipeline's next natural run rather than firing it.

## Proof it earns its keep

The first production run of this exact pattern caught three real defects in one pass —
two near-duplicate surface pairs and a two-week-stale process header — and its escalation
was on the owner's phone about 90 seconds later. The system had been "all green" for
weeks. Green loops are not the goal; a system that notices its own drift is.

And register the audit itself:

```yaml
  - id: nightly-invariants
    purpose: Deterministic drift checks on the system's own artifacts; escalates to the daily surface.
    host: hosted-ci
    state: live
    cadence: every 1 day
    actions: [read, write]
    kill: "Disable the workflow in the CI provider."
```
