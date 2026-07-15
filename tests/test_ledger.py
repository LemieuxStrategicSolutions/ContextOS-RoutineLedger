from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from contextos_routineledger.cli import main
from contextos_routineledger.health import (
    ERROR,
    WARNING,
    cadence_minutes,
    check_health,
    load_runs,
)
from contextos_routineledger.registry import load_registry, validate_registry
from contextos_routineledger.schema import SchemaValidator, load_schema

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
VALIDATOR = SchemaValidator(load_schema(ROOT / "schema" / "routine.schema.json"))
NOW = dt.datetime(2030, 6, 1, 12, 0)

BASE = {
    "id": "a-routine",
    "purpose": "Do a thing.",
    "owner": "sam",
    "host": "box",
    "state": "live",
    "cadence": "every 15m",
    "actions": ["read"],
    "run_log": "runs.jsonl",
    "kill": "Disable the task.",
}


def write_registry(routines) -> Path:
    import yaml

    path = Path(tempfile.mkdtemp()) / "registry.md"
    path.write_text("---\n" + yaml.safe_dump({"routines": routines}) + "---\n\n# Registry\n", encoding="utf-8")
    return path


def write_runs(lines) -> Path:
    import json

    path = Path(tempfile.mkdtemp()) / "runs.jsonl"
    path.write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
    return path


def loaded(routines):
    registry, issues = load_registry(write_registry(routines))
    assert issues == [], issues
    return registry


def msgs(items):
    return " ".join(getattr(i, "message", "") for i in items)


class RegistryRuleTests(unittest.TestCase):
    def test_valid_routine_passes(self):
        self.assertEqual([], validate_registry(loaded([dict(BASE)]), VALIDATOR))

    def test_live_routine_must_name_a_run_log(self):
        r = dict(BASE); r.pop("run_log")
        self.assertIn("must name where its runs are recorded", msgs(validate_registry(loaded([r]), VALIDATOR)))

    def test_running_routine_must_document_a_kill_switch(self):
        r = dict(BASE); r.pop("kill")
        self.assertIn("must document how to stop it", msgs(validate_registry(loaded([r]), VALIDATOR)))

    def test_consequential_action_requires_a_named_approver(self):
        r = dict(BASE); r["actions"] = ["read", "publish"]
        self.assertIn("must name the human who approved", msgs(validate_registry(loaded([r]), VALIDATOR)))

    def test_consequential_action_with_approver_passes(self):
        r = dict(BASE); r["actions"] = ["read", "publish"]; r["approved_by"] = "sam"
        self.assertEqual([], validate_registry(loaded([r]), VALIDATOR))

    def test_read_only_routine_needs_no_approver(self):
        r = dict(BASE); r["actions"] = ["read", "draft"]
        self.assertEqual([], validate_registry(loaded([r]), VALIDATOR))

    def test_duplicate_ids_are_rejected(self):
        self.assertIn("duplicate routine id", msgs(validate_registry(loaded([dict(BASE), dict(BASE)]), VALIDATOR)))

    def test_id_must_be_kebab_case(self):
        r = dict(BASE); r["id"] = "Not Kebab"
        self.assertIn("kebab-case", msgs(validate_registry(loaded([r]), VALIDATOR)))

    def test_retired_routine_must_say_when(self):
        r = dict(BASE); r["state"] = "retired"; r.pop("kill")
        self.assertIn("must say when", msgs(validate_registry(loaded([r]), VALIDATOR)))

    def test_unknown_field_is_rejected(self):
        r = dict(BASE); r["bogus"] = "x"
        self.assertIn("not an allowed property", msgs(validate_registry(loaded([r]), VALIDATOR)))

    def test_unknown_action_is_rejected(self):
        r = dict(BASE); r["actions"] = ["telepathy"]
        self.assertIn("must be one of", msgs(validate_registry(loaded([r]), VALIDATOR)))


class CadenceTests(unittest.TestCase):
    def test_parses_common_forms(self):
        self.assertEqual(15, cadence_minutes("every 15m"))
        self.assertEqual(120, cadence_minutes("every 2 hours"))
        self.assertEqual(1440, cadence_minutes("every 1 day"))
        self.assertEqual(10080, cadence_minutes("every 1 week"))

    def test_non_interval_forms_return_none(self):
        for value in ("weekdays at 9am", "0 9 * * 1", "", "sometimes", None):
            self.assertIsNone(cadence_minutes(value))


class HealthTests(unittest.TestCase):
    def _runs(self, lines):
        runs, issues = load_runs(write_runs(lines))
        self.assertEqual([], issues)
        return runs

    def test_recent_successful_run_is_healthy(self):
        runs = self._runs([{"routine": "a-routine", "at": "2030-06-01T11:55:00", "ok": True}])
        self.assertEqual([], check_health(loaded([dict(BASE)]), runs, NOW))

    def test_silence_past_the_grace_window_is_an_error(self):
        runs = self._runs([{"routine": "a-routine", "at": "2030-06-01T06:00:00", "ok": True}])
        found = check_health(loaded([dict(BASE)]), runs, NOW)
        self.assertIn("nobody noticed stopping", msgs(found))
        self.assertEqual(ERROR, found[0].severity)

    def test_one_missed_tick_is_tolerated(self):
        # 20 minutes of silence on a 15m cadence is noise, not a stopped routine.
        runs = self._runs([{"routine": "a-routine", "at": "2030-06-01T11:40:00", "ok": True}])
        self.assertEqual([], check_health(loaded([dict(BASE)]), runs, NOW))

    def test_routine_that_never_succeeded_is_an_error(self):
        runs = self._runs([{"routine": "a-routine", "at": "2030-06-01T11:55:00", "ok": False}])
        found = check_health(loaded([dict(BASE)]), runs, NOW)
        self.assertIn("never successfully", msgs(found))

    def test_running_but_failing_is_flagged(self):
        runs = self._runs([
            {"routine": "a-routine", "at": "2030-06-01T11:00:00", "ok": True},
            {"routine": "a-routine", "at": "2030-06-01T11:55:00", "ok": False},
        ])
        self.assertIn("running but failing", msgs(check_health(loaded([dict(BASE)]), runs, NOW)))

    def test_retired_routine_that_still_runs_is_a_zombie(self):
        r = dict(BASE); r["state"] = "retired"; r["retired_on"] = "2030-04-01"
        runs = self._runs([{"routine": "a-routine", "at": "2030-05-20T09:00:00", "ok": True}])
        found = check_health(loaded([r]), runs, NOW)
        self.assertIn("still live somewhere", msgs(found))
        self.assertEqual(ERROR, found[0].severity)

    def test_retired_routine_that_stopped_is_fine(self):
        r = dict(BASE); r["state"] = "retired"; r["retired_on"] = "2030-06-01"
        runs = self._runs([{"routine": "a-routine", "at": "2030-03-01T09:00:00", "ok": True}])
        self.assertEqual([], check_health(loaded([r]), runs, NOW))

    def test_a_run_from_nowhere_is_unregistered(self):
        runs = self._runs([
            {"routine": "a-routine", "at": "2030-06-01T11:55:00", "ok": True},
            {"routine": "who-scheduled-this", "at": "2030-06-01T11:00:00", "ok": True},
        ])
        found = check_health(loaded([dict(BASE)]), runs, NOW)
        self.assertIn("nobody declared", msgs(found))

    def test_registered_but_never_run_is_a_warning(self):
        found = check_health(loaded([dict(BASE)]), [], NOW)
        self.assertEqual(WARNING, found[0].severity)
        self.assertIn("never run", msgs(found))

    def test_non_interval_cadence_cannot_detect_silence(self):
        r = dict(BASE); r["cadence"] = "weekdays at 9am"
        runs = self._runs([{"routine": "a-routine", "at": "2029-01-01T09:00:00", "ok": True}])
        found = check_health(loaded([r]), runs, NOW)
        self.assertIn("silence cannot be detected", msgs(found))

    def test_paused_routine_is_not_expected_to_run(self):
        r = dict(BASE); r["state"] = "paused"
        self.assertEqual([], check_health(loaded([r]), [], NOW))


class RunLogTests(unittest.TestCase):
    def test_bad_json_is_reported(self):
        path = Path(tempfile.mkdtemp()) / "runs.jsonl"
        path.write_text("{not json}\n", encoding="utf-8")
        _, issues = load_runs(path)
        self.assertIn("invalid JSON", msgs(issues))

    def test_unparseable_timestamp_is_reported(self):
        _, issues = load_runs(write_runs([{"routine": "a", "at": "whenever"}]))
        self.assertIn("unparseable timestamp", msgs(issues))

    def test_missing_fields_are_reported(self):
        _, issues = load_runs(write_runs([{"routine": "a"}]))
        self.assertIn("needs at least", msgs(issues))


class ExampleTests(unittest.TestCase):
    def test_example_registry_validates(self):
        registry, issues = load_registry(EXAMPLES / "registry.md")
        self.assertEqual([], issues)
        self.assertEqual([], validate_registry(registry, VALIDATOR))

    def test_example_fixture_exercises_every_check(self):
        registry, _ = load_registry(EXAMPLES / "registry.md")
        runs, _ = load_runs(EXAMPLES / "runs.jsonl")
        checks = {f.check for f in check_health(registry, runs, NOW)}
        expected = {"silent", "zombie", "failing", "unregistered", "never-ran"}
        self.assertEqual(expected, checks, f"missing: {expected - checks}")

    def test_cli_validate_exits_zero(self):
        self.assertEqual(0, main(["validate", str(EXAMPLES / "registry.md")]))

    def test_cli_health_exits_nonzero_on_a_drifted_fixture(self):
        self.assertEqual(1, main(["health", str(EXAMPLES / "registry.md"),
                                  "--runs", str(EXAMPLES / "runs.jsonl"), "--as-of", "2030-06-01T12:00:00"]))


if __name__ == "__main__":
    unittest.main()
