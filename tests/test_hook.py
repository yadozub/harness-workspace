"""Checks of the protocol reminder that runs as a lifecycle hook.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "fixtures")
HOOK = os.path.join(ROOT, "tools", "hook.py")
PROJECT_VARIABLE = "ZCODE_PROJECT_DIR"
AMBIENT = ("ZCODE_PROJECT_DIR", "CLAUDE_PROJECT_DIR")


def copy_fixtures(case):
    """Give a test a temporary copy of the fixtures that it may write into."""
    folder = tempfile.mkdtemp(prefix="hw-hook-")
    case.addCleanup(shutil.rmtree, folder, True)
    shutil.copytree(FIXTURES, folder, dirs_exist_ok=True)
    return os.path.join(folder, "workspace")


def call(*args, project=None, cwd=None, script=HOOK, stdin=None):
    """Run the hook the way a harness does.

    ``project`` is the directory the harness injects; without it the script has
    to fall back to its working directory. ``stdin`` is the event document a
    harness passes on. The variables of the machine the tests run on are never
    passed on.
    """
    command = [sys.executable, "-I", script] + list(args)
    env = {name: value for name, value in os.environ.items() if name not in AMBIENT}
    if project is not None:
        env[PROJECT_VARIABLE] = project
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd, input=stdin)


def run(event, workspace, session="abc"):
    return call(event, "--workspace", workspace, "--session", session, project=workspace)


def document(event, session="abc", cwd=None):
    """Build the event document a harness passes on standard input."""
    return json.dumps({"hook_event_name": {"start": "SessionStart", "stop": "Stop"}[event], "session_id": session, "cwd": cwd})


def log_records(workspace):
    with open(os.path.join(workspace, "hooks", "log.jsonl"), encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def injected(result):
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


class Start(unittest.TestCase):
    def test_injects_the_workspace_state_and_logs_the_run(self):
        workspace = copy_fixtures(self)
        result = run("start", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(payload["hookEventName"], "SessionStart")
        self.assertIn("Active tasks: 2", payload["additionalContext"])
        self.assertIn("Open sessions: 2", payload["additionalContext"])
        marker = hashlib.sha256(b"abc").hexdigest()[:12] + ".json"
        self.assertEqual(set(os.listdir(os.path.join(workspace, "hooks"))), {"log.jsonl", marker})
        records = log_records(workspace)
        self.assertEqual([record["event"] for record in records], ["start"])
        self.assertTrue(records[0]["ok"])
        self.assertNotIn("abc", json.dumps(records), "the identifier is stored as a hash only")

    def test_a_broken_workspace_stays_silent_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as empty:
            result = run("start", empty)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_an_unexpanded_placeholder_counts_as_no_session(self):
        workspace = copy_fixtures(self)
        result = run("start", workspace, session="${CLAUDE_SESSION_ID}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual([name for name in os.listdir(os.path.join(workspace, "hooks")) if name.endswith(".json")], [])

    def test_a_later_start_keeps_the_first_start_time_and_the_reminder_state(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        marker = os.path.join(workspace, "hooks", hashlib.sha256(b"abc").hexdigest()[:12] + ".json")
        with open(marker, "w", encoding="utf-8") as handle:
            json.dump({"started": 1000.0, "reminded": True}, handle)
        run("start", workspace)
        with open(marker, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["started"], 1000.0)
        self.assertTrue(state["reminded"])

    def test_an_old_marker_is_removed_at_the_next_start(self):
        workspace = copy_fixtures(self)
        os.makedirs(os.path.join(workspace, "hooks"))
        stale = os.path.join(workspace, "hooks", "stale.json")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("{}")
        old = time.time() - 40 * 86400
        os.utime(stale, (old, old))
        run("start", workspace)
        self.assertEqual(set(os.listdir(os.path.join(workspace, "hooks"))), {"log.jsonl", hashlib.sha256(b"abc").hexdigest()[:12] + ".json"})


class Stop(unittest.TestCase):
    def test_no_reminder_without_a_start_in_the_same_session(self):
        workspace = copy_fixtures(self)
        result = run("stop", workspace)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(log_records(workspace)[-1]["reason"], "no start in this session")

    def test_silent_while_no_open_row_was_touched(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        result = run("stop", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(log_records(workspace)[-1]["reason"], "no open row touched")

    def test_reminds_once_when_an_open_row_was_touched(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        journal = os.path.join(workspace, "sessions", "2026-01-08-harbor-lighthouse.md")
        later = time.time() + 5
        os.utime(journal, (later, later))
        first = run("stop", workspace)
        payload = json.loads(first.stdout)["hookSpecificOutput"]
        self.assertEqual(payload["hookEventName"], "Stop")
        self.assertIn("1 row(s) of the session registry are still open", payload["additionalContext"])
        self.assertIn("do nothing", payload["additionalContext"])
        second = run("stop", workspace)
        self.assertEqual(second.stdout, "")
        records = log_records(workspace)
        self.assertEqual([record["event"] for record in records], ["start", "stop", "stop"])
        self.assertEqual([record.get("reminded") for record in records[1:]], [True, False])


class OnlyInTheWorkspace(unittest.TestCase):
    """The hook is declared once for a harness and acts only in the sessions of its workspace."""

    def test_silent_in_a_session_of_another_workspace(self):
        workspace = copy_fixtures(self)
        other = os.path.join(tempfile.gettempdir(), "another-project")
        for event in ("start", "stop"):
            result = call(event, "--workspace", workspace, project=other)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(os.path.join(workspace, "hooks")))

    def test_a_directory_that_only_shares_the_prefix_is_another_workspace(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, project=workspace + "-more")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(os.path.join(workspace, "hooks")))

    def test_a_subdirectory_of_the_workspace_counts_as_inside(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, "--session", "abc", project=os.path.join(workspace, "sessions"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "ZCODE_PROJECT_DIR")

    def test_without_an_injected_directory_the_working_directory_decides(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, "--session", "abc", cwd=workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "cwd")

    def test_an_unexpanded_directory_variable_falls_back_to_the_working_directory(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, "--session", "abc", project="${ZCODE_PROJECT_DIR}", cwd=workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "cwd")


class EventDocument(unittest.TestCase):
    """A harness that passes the event as a document on standard input is served with ``--session -``."""

    OUTSIDE = tempfile.gettempdir()  # a directory that exists and lies outside every test workspace

    def test_the_session_and_its_directory_come_from_the_document(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, "--session", "-", cwd=self.OUTSIDE, stdin=document("start", cwd=workspace))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "stdin:cwd")
        marker = hashlib.sha256(b"abc").hexdigest()[:12] + ".json"
        self.assertTrue(os.path.exists(os.path.join(workspace, "hooks", marker)))

    def test_a_session_of_another_workspace_stays_silent(self):
        workspace = copy_fixtures(self)
        for event in ("start", "stop"):
            result = call(event, "--workspace", workspace, "--session", "-", cwd=workspace, stdin=document(event, cwd=self.OUTSIDE))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(os.path.join(workspace, "hooks")))

    def test_an_injected_directory_comes_before_the_document(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, "--session", "-", project=workspace, cwd=self.OUTSIDE, stdin=document("start", cwd=self.OUTSIDE))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "ZCODE_PROJECT_DIR")

    def test_an_unreadable_or_empty_document_changes_nothing(self):
        for text in ("not a document", "[]", "", '{"session_id": "abc"}'):
            with self.subTest(text=text):
                workspace = copy_fixtures(self)
                result = call("start", "--workspace", workspace, "--session", "-", cwd=workspace, stdin=text)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Active tasks: 2", injected(result))
                self.assertEqual(log_records(workspace)[0]["project"], "cwd")

    def test_stop_finds_the_session_the_document_names(self):
        workspace = copy_fixtures(self)
        call("start", "--workspace", workspace, "--session", "-", cwd=workspace, stdin=document("start", cwd=workspace))
        journal = os.path.join(workspace, "sessions", "2026-01-08-harbor-lighthouse.md")
        later = time.time() + 5
        os.utime(journal, (later, later))
        result = call("stop", "--workspace", workspace, "--session", "-", cwd=workspace, stdin=document("stop", cwd=workspace))
        payload = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(payload["hookEventName"], "Stop")
        self.assertIn("1 row(s) of the session registry are still open", payload["additionalContext"])


class NeverFails(unittest.TestCase):
    """Every path a harness can reach ends with code 0 and no document."""

    def test_a_wrong_argument_exits_zero(self):
        workspace = copy_fixtures(self)
        for arguments in (("start", "--no-such-option"), (), ("later",)):
            result = call(*(arguments + ("--workspace", workspace)), project=workspace)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(os.path.join(workspace, "hooks")))

    def test_a_missing_reader_exits_zero_and_logs_the_error(self):
        workspace = copy_fixtures(self)
        with tempfile.TemporaryDirectory() as folder:
            alone = os.path.join(folder, "hook.py")
            shutil.copy(HOOK, alone)
            result = call("start", "--workspace", workspace, project=workspace, script=alone)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(log_records(workspace)[-1]["ok"])


if __name__ == "__main__":
    unittest.main()
