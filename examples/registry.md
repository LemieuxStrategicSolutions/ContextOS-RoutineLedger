---
routines:
  - id: daily-capture-loop
    purpose: Turn phone captures into today's note and reconcile the task list.
    owner: sam
    host: always-on-box
    state: live
    cadence: every 15m
    actions: [read, write, draft]
    run_log: runs.jsonl
    kill: "Disable the scheduled task; remove daily-loop/.processor.lock if one is held."

  - id: weekly-review-digest
    purpose: Summarize the week's decisions and open commitments.
    owner: sam
    host: always-on-box
    state: live
    cadence: every 1 week
    actions: [read, draft]
    run_log: runs.jsonl
    kill: "Disable the scheduled task."

  - id: release-announcer
    purpose: Post release notes to the public changelog once a release is tagged.
    owner: sam
    host: ci
    state: live
    cadence: every 1 day
    actions: [read, publish]
    approved_by: sam
    run_log: runs.jsonl
    kill: "Disable the workflow in CI settings."

  - id: link-checker
    purpose: Check the docs for dead links.
    owner: sam
    host: ci
    state: live
    cadence: every 1 day
    actions: [read]
    run_log: runs.jsonl
    kill: "Disable the workflow in CI settings."

  - id: inbox-triage
    purpose: Draft replies for the morning queue.
    owner: sam
    host: laptop
    state: testing
    cadence: every 2 hours
    actions: [read, draft]
    run_log: runs.jsonl
    kill: "Remove the scheduled task."

  - id: legacy-report-mailer
    purpose: Mailed the old weekly report. Replaced by weekly-review-digest.
    owner: sam
    host: always-on-box
    state: retired
    cadence: every 1 week
    actions: [read, send]
    approved_by: sam
    retired_on: 2030-04-01
    kill: "Already removed from the scheduler."
---

# Automation registry

Every scheduled routine on every machine is listed here, or it does not run.

This file is the cross-system index: scheduled work lives machine-local and is invisible to
every other place you look, so without one list there is no inventory — and no kill-switch
list when something misbehaves at 3am.

Run `routineledger health registry.md --runs runs.jsonl` to check that this file still
describes reality.
