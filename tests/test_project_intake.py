"""Exercise the actual workflow retry boundary without network or real sleeps."""
from __future__ import annotations

import os
import json
import sys
from pathlib import Path
import subprocess
import tempfile
import textwrap
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


def workflow_helpers() -> str:
    lines = (ROOT / ".github/workflows/project-intake.yml").read_text().splitlines(True)
    start = lines.index("        run: |\n") + 1
    end = next(i for i in range(start, len(lines)) if "issue_json=\"$(project_intake_gh" in lines[i])
    return textwrap.dedent("".join(lines[start:end]))


FIXTURE = r'''
fake_operation() {
  local count=0
  [[ ! -f "$FIXTURE/count" ]] || count="$(cat "$FIXTURE/count")"
  count=$(( count + 1 ))
  printf '%s' "$count" > "$FIXTURE/count"
  # Model idempotent item-add before a subsequent field operation fails.
  [[ -f "$FIXTURE/item" ]] || printf 'item-1' > "$FIXTURE/item"
  if (( count <= FAILURES )); then
    printf '%s\n' "$FAILURE_TEXT" >&2
    return 1
  fi
  printf 'item-1\n'
}
gh() {
  [[ "$*" == 'api rate_limit --jq '* ]] || return 99
  [[ "$RATE_READ_FAILURE" != '1' ]] || return 1
  printf 'called\n' >> "$FIXTURE/rate_reads"
  printf '%s\t%s\n' "$RATE_REMAINING" "$RATE_RESET"
}
sleep() {
  printf '%s\n' "$1" >> "$FIXTURE/sleeps"
  SECONDS=$(( SECONDS + $1 ))
}
project_intake_gh 'sync test item' fake_operation
'''


class ProjectIntakeRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.fixture = Path(self.directory.name)

    def run_script(self, *, failures: int, message: str, remaining: int = 20,
                   reset: int = 0, rate_read_failure: bool = False) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, GH_TOKEN="fixture-only", GITHUB_REPOSITORY="basefoundry/base-cli-demo",
                   BASE_PROJECT_ISSUE_NUMBER="63", FIXTURE=str(self.fixture),
                   FAILURES=str(failures), FAILURE_TEXT=message,
                   RATE_REMAINING=str(remaining), RATE_RESET=str(reset),
                   RATE_READ_FAILURE="1" if rate_read_failure else "0")
        return subprocess.run(["bash", "-c", workflow_helpers() + FIXTURE],
                              env=env, capture_output=True, text=True, timeout=10)

    def calls(self) -> int:
        return int((self.fixture / "count").read_text())

    def sleeps(self) -> list[str]:
        path = self.fixture / "sleeps"
        return path.read_text().splitlines() if path.exists() else []

    def test_recovers_after_two_transient_failures(self) -> None:
        result = self.run_script(failures=2, message="secondary rate limit; Retry-After: 1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "item-1\n")
        self.assertEqual(self.calls(), 3)
        self.assertEqual(self.sleeps(), ["1", "1"])

    def test_retry_after_outside_budget_stops_without_early_retry(self) -> None:
        result = self.run_script(failures=9, message="rate limit; Retry-After: 600")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 1)
        self.assertEqual(self.sleeps(), [])
        self.assertIn("gh workflow run project-intake.yml", result.stderr)
        self.assertIn("issue_number=63", result.stderr)

    def test_reset_header_is_not_clamped_to_an_early_retry(self) -> None:
        reset = int(time.time()) + 1000
        result = self.run_script(failures=9, message=f"rate limit; X-RateLimit-Reset: {reset}")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 1)
        self.assertEqual(self.sleeps(), [])

    def test_observed_graphql_quota_uses_rest_reset_read(self) -> None:
        result = self.run_script(failures=9, message="API rate limit already exceeded",
                                 remaining=0, reset=int(time.time()) + 3600)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 1)
        self.assertEqual(self.sleeps(), [])
        self.assertTrue((self.fixture / "rate_reads").exists())
        self.assertIn("rerun", result.stderr.lower())

    def test_persistent_pressure_has_bounded_attempts_and_replay(self) -> None:
        result = self.run_script(failures=9, message="secondary rate limit; retry-after: 01")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 3)
        self.assertEqual(self.sleeps(), ["1", "1"])
        self.assertIn("issue_number=63", result.stderr)

    def test_partial_sync_can_be_replayed_without_duplicate_item(self) -> None:
        first = self.run_script(failures=1, message="rate limit; Retry-After: 600")
        self.assertNotEqual(first.returncode, 0)
        self.assertEqual(self.calls(), 1)
        second = self.run_script(failures=1, message="rate limit; Retry-After: 600")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, "item-1\n")
        self.assertEqual((self.fixture / "item").read_text(), "item-1")
        self.assertEqual(self.calls(), 2)

    def test_rate_endpoint_failure_retains_bounded_recovery(self) -> None:
        result = self.run_script(failures=9, message="API rate limit already exceeded", rate_read_failure=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 3)
        self.assertEqual(self.sleeps(), ["60", "60"])
        self.assertNotIn("unbound variable", result.stderr)
        self.assertIn("issue_number=63", result.stderr)

    def test_auth_failure_is_not_retried(self) -> None:
        result = self.run_script(failures=9, message="HTTP 401: Bad credentials")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 1)
        self.assertEqual(self.sleeps(), [])
        self.assertFalse((self.fixture / "rate_reads").exists())

    def test_non_retryable_failure_is_not_retried(self) -> None:
        result = self.run_script(failures=9, message="HTTP 403: Resource not accessible")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), 1)
        self.assertEqual(self.sleeps(), [])
        self.assertFalse((self.fixture / "rate_reads").exists())


FULL_GH_FIXTURE = r'''
import json, os, pathlib, sys
args = sys.argv[1:]
p = pathlib.Path(os.environ["FIXTURE"]) / "full_state.json"
state = json.loads(p.read_text())
def save():
    p.write_text(json.dumps(state))
def result(value):
    save()
    print(value if isinstance(value, str) else json.dumps(value))
    sys.exit(0)
if args[:2] == ["issue", "view"]:
    result({"state": state.get("issue_state", "OPEN"), "url": "https://github.com/basefoundry/base-cli-demo/issues/63"})
if args[:2] == ["project", "list"]:
    result({"projects": [{"title": "base-cli-demo", "number": 15}]})
if args[:2] == ["project", "view"]:
    result("PVT_fixture")
if args[:2] == ["project", "item-add"]:
    if not state.get("item_exists"):
        state["item_exists"] = True
        state["created"] = state.get("created", 0) + 1
    result("PVTI_fixture")
if args[:2] == ["api", "graphql"]:
    assert "id=PVTI_fixture" in args, args
    query = args[args.index("-f") + 1]
    assert "node(id: $id)" in query and "fieldValues(first: 100)" in query, query
    node = {"__typename": "ProjectV2Item", "id": "PVTI_fixture",
            "project": {"id": "PVT_fixture"},
            "fieldValues": {"pageInfo": {"hasNextPage": False}, "nodes": [
                {"name": value, "field": {"name": key.title()}}
                for key, value in state.get("fields", {}).items()]}}
    fault = state.get("node_fault")
    if fault == "missing":
        node = None
    elif fault == "wrong_id":
        node["id"] = "PVTI_other"
    elif fault == "wrong_project":
        node["project"]["id"] = "PVT_other"
    elif fault == "wrong_type":
        node["__typename"] = "Issue"
    elif fault == "truncated":
        node["fieldValues"]["pageInfo"]["hasNextPage"] = True
    result({"data": {"node": node}})
if args[:2] == ["project", "item-list"]:
    if state.get("reject_broad_scan"):
        print("API rate limit already exceeded; Retry-After: 600", file=sys.stderr)
        sys.exit(1)
    result({"items": [{"id": "PVTI_fixture", **state.get("fields", {})}]})
if args[:2] == ["project", "field-list"]:
    if state.get("fail_after_add") and not state.get("failed"):
        state["failed"] = True
        save()
        print("API rate limit already exceeded; Retry-After: 600", file=sys.stderr)
        sys.exit(1)
    options = {"Status": ["Backlog", "Done", "Ready", "In Progress", "In Review"],
               "Priority": ["P1", "P2"], "Size": ["S", "M"], "Area": ["Product", "Docs"],
               "Initiative": ["Adoption Polish"]}
    result({"fields": [{"id": name, "name": name,
                         "options": [{"id": value, "name": value} for value in values]}
                        for name, values in options.items()]})
if args[:2] == ["project", "item-edit"]:
    name = args[args.index("--field-id") + 1]
    value = args[args.index("--single-select-option-id") + 1]
    state.setdefault("fields", {})[name.lower()] = value
    result("")
print("Unexpected fixture call: " + repr(args), file=sys.stderr)
sys.exit(99)
'''


class ProjectIntakeReplayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.fixture = Path(self.directory.name)
        gh = self.fixture / "gh"
        gh.write_text("#!" + sys.executable + "\n" + FULL_GH_FIXTURE)
        gh.chmod(0o755)
        sleeper = self.fixture / "sleep"
        sleeper.write_text("#!/bin/sh\nexit 0\n")
        sleeper.chmod(0o755)
        self.state_path = self.fixture / "full_state.json"

    def run_workflow(self, state=None):
        if state is not None:
            self.state_path.write_text(json.dumps(state))
        workflow = (ROOT / ".github/workflows/project-intake.yml").read_text().splitlines(True)
        start = workflow.index("        run: |\n") + 1
        script = textwrap.dedent("".join(workflow[start:]))
        env = dict(os.environ, PATH=str(self.fixture) + os.pathsep + os.environ["PATH"],
                   GH_TOKEN="fixture-only", GITHUB_REPOSITORY="basefoundry/base-cli-demo",
                   FIXTURE=str(self.fixture), BASE_PROJECT_OWNER="basefoundry",
                   BASE_PROJECT_TITLE="base-cli-demo", BASE_PROJECT_ISSUE_NUMBER="63",
                   BASE_PROJECT_DEFAULT_OPEN_STATUS="Backlog", BASE_PROJECT_DEFAULT_CLOSED_STATUS="Done",
                   BASE_PROJECT_DEFAULT_PRIORITY="P2", BASE_PROJECT_DEFAULT_SIZE="S",
                   BASE_PROJECT_DEFAULT_AREA="Product", BASE_PROJECT_DEFAULT_INITIATIVE="Adoption Polish")
        result = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=15)
        return result, json.loads(self.state_path.read_text())

    def test_real_workflow_replays_partial_item_add_and_preserves_fields(self):
        first, state = self.run_workflow({"fail_after_add": True, "fields": {"status": "In Progress", "priority": "P1"}})
        self.assertNotEqual(first.returncode, 0)
        self.assertEqual(state["created"], 1)
        self.assertEqual(state["fields"], {"status": "In Progress", "priority": "P1"})
        second, state = self.run_workflow()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(state["created"], 1)
        self.assertEqual(state["fields"]["status"], "In Progress")
        self.assertEqual(state["fields"]["priority"], "P1")
        self.assertEqual(state["fields"]["size"], "S")
        third, repeated = self.run_workflow()
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertEqual(repeated, state)

    def test_exact_item_read_avoids_costly_project_scan(self):
        result, state = self.run_workflow({"reject_broad_scan": True,
                                          "fields": {"status": "In Progress", "priority": "P1"}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(state["fields"]["status"], "In Progress")
        self.assertEqual(state["fields"]["priority"], "P1")
        self.assertEqual(state["created"], 1)

    def test_invalid_exact_item_read_stops_before_field_writes(self):
        for fault in ("missing", "wrong_id", "wrong_project", "wrong_type", "truncated"):
            with self.subTest(fault=fault):
                original = {"status": "In Progress", "priority": "P1"}
                result, state = self.run_workflow({"node_fault": fault, "fields": original})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(state["fields"], original)
                self.assertIn("Project item readback", result.stderr)

    def test_closed_and_reopened_status_mapping_is_preserved(self):
        closed, state = self.run_workflow({"issue_state": "CLOSED", "fields": {"status": "In Progress"}})
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertEqual(state["fields"]["status"], "Done")
        state["issue_state"] = "OPEN"
        reopened, state = self.run_workflow(state)
        self.assertEqual(reopened.returncode, 0, reopened.stderr)
        self.assertEqual(state["fields"]["status"], "Backlog")


if __name__ == "__main__":
    unittest.main()
