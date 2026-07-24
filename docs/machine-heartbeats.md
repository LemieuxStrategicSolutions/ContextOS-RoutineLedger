# Machine heartbeats

The registry and `health` answer *"is the routine running?"* This pattern answers the
question underneath it: **"is the machine alive?"** — because on a fleet with an always-on
box, every local routine's health silently assumes the host is up, and nothing verifies
that assumption.

## The failure this exists for

A production deployment learned it the hard way: the always-on machine's only evidence of
life was a log written *as a side effect of one routine*. When that routine was retired
(deliberately, correctly), the machine went observationally dark — and stayed
indistinguishable from dead for a week, with every service on it actually running fine.
Two AI sessions then disagreed about whether the box was even awake, and nothing could
settle the argument.

Two rules fall out:

1. **A side-effect log is not a heartbeat.** The beat must be a dedicated job, independent
   of every workload it vouches for, surviving any other routine's retirement.
2. **A dead machine cannot report that it is dead.** The *freshness check* must run
   somewhere else — a hosted CI runner, another machine, anywhere off-box.

## The beat (on each always-on machine)

Dumb on purpose: no LLM, no git, no cloud-synced paths (which dodges the launchd/TCC trap
— see the main repo's `GOTCHAS.md` #1 and #12). It snapshots which services are up and
POSTs one line to an HTTPS endpoint you already authenticate to — a capture worker with a
shared key is ideal, because it means **no new credentials anywhere**.

```bash
#!/bin/bash
# machine-heartbeat.sh — run from launchd/cron every ~2h. Local copy on real disk.
set -u
KEY_FILE="$HOME/.config/yourorg/capture-key"       # chmod 600, installed once by hand
URL="https://your-capture-worker.example/heartbeat"
HOST="$(hostname -s)"

# lane liveness: which of the services this box is *for* are actually up?
lane=""
for svc in relay-watcher sync-loop process-watchdog; do
  launchctl list 2>/dev/null | grep -q "$svc" && lane="$lane $svc=up"
done
curl -s -m 2 http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && lane="$lane local-llm=up"
[ -n "$lane" ] || lane=" lane=none"

LINE="$(date '+%Y-%m-%d %H:%M:%S %Z') host=$HOST${lane}"
for i in 1 2 3; do
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 15 -X POST \
    -H "X-Capture-Key: $(cat "$KEY_FILE")" -H "X-Host: $HOST" \
    --data "$LINE" "$URL")
  [ "$code" = "200" ] && exit 0
  sleep 10
done
echo "heartbeat POST failed ($code)" >&2; exit 1
```

The **lane snapshot is the point**, not a nicety: "the box answers ping" is a much weaker
claim than "the box is up *and* the four services it exists to run are up." One line
answers both.

## The endpoint (append to a repo file)

If your capture worker already commits captures to a git repo via the contents API, add a
route that appends the beat to `heartbeat/<host>.log` (GET sha → append → PUT, capped at a
few hundred lines). Two details that matter:

- **Scope the path so nothing downstream fires.** Beats should not trigger your capture
  pipeline; commit them outside any watched path.
- One writer per host file on a slow cadence means the GET/PUT race window is irrelevant.

## The freshness check (off-box)

A scheduled CI job (or any second machine) parses the last line of each `heartbeat/*.log`
and escalates when a beat is older than ~3 missed cycles — same grace logic as `health
--grace`. Route the escalation to the surface the owner actually reads (see
[`nightly-invariants.md`](nightly-invariants.md), which includes this as check I4).

## Registering it

The beat is itself an automation — it goes in the registry like everything else:

```yaml
  - id: machine-heartbeat-<host>
    purpose: Liveness beat for the always-on box and its service lane.
    host: <host>
    state: live
    cadence: every 2 hours
    actions: [write]
    kill: "launchctl unload ~/Library/LaunchAgents/<label>.plist"
```
