# Contributing

Contributions must preserve the two rules: an automation is registered before it runs, and
a registered automation cannot fail quietly.

## Development

```sh
python3 -m venv .venv && source .venv/bin/activate && python -m pip install -e .
PYTHONPATH=src python -m unittest discover -s tests -v
routineledger health examples/registry.md --runs examples/runs.jsonl --as-of 2030-06-01T12:00
```

## Pull requests

- A new check needs positive AND negative tests, a row in the README table, and a seeded
  case in `examples/` — the fixture is expected to exercise every check.
- Never make a check guess. Every finding is a routine, a fact, and a number. If it needs a
  model to decide, it doesn't belong here.
- Keep examples synthetic. Never include a real registry, host, contact, credential, or
  machine-specific path.
