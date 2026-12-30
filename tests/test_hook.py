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
LIGHTHOUSE = "2026-01-08-harbor-lighthouse.md"
BOREALIS = "2026-01-09-borealis-start.md"
CLOSED_STDOUT = '''
import runpy
import sys


class Closed:
    def reconfigure(self, **options):
        pass

    def write(self, text):
        raise OSError("closed")

    def flush(self):
        pass


hook, workspace = sys.argv[1], sys.argv[2]
sys.stdout = Closed()
sys.argv = [hook, "prompt", "--workspace", workspace, "--session", "abc"]
runpy.run_path(hook, run_name="__main__")
'''
REFUSED_REPLACE = '''
import os
import runpy
import sys


def refuse(source, target):
    raise OSError("the marker cannot be replaced")


os.replace = refuse
hook, workspace = sys.argv[1], sys.argv[2]
sys.argv = [hook, "prompt", "--workspace", workspace, "--session", "abc"]
runpy.run_path(hook, run_name="__main__")
'''


def copy_fixtures(case):
    """Give a test a temporary copy of the fixtures that it may write into.

    Every file of the copy is stamped a day back, so that a journal counts as
    changed during a turn only when a test stamps it. Without this the tests
    would depend on the age of the files in the checkout: in a fresh clone
    every file is new.
    """
    folder = tempfile.mkdtemp(prefix="hw-hook-")
    case.addCleanup(shutil.rmtree, folder, True)
    shutil.copytree(FIXTURES, folder, dirs_exist_ok=True)
    old = time.time() - 86400
    for base, _, names in os.walk(folder):
        for name in names:
            os.utime(os.path.join(base, name), (old, old))
    return os.path.join(folder, "workspace")


def call(*args, project=None, cwd=None, script=HOOK, stdin=None, wait=None):
    """Run the hook the way a harness does.

    ``project`` is the directory the harness injects; without it the script has
    to fall back to its working directory. ``stdin`` is the event document a
    harness passes on. ``wait`` shortens the time the script waits for the lock
    of a marker. The variables of the machine the tests run on are never passed on.
    """
    command = [sys.executable, "-I", script] + list(args)
    env = {name: value for name, value in os.environ.items() if name not in AMBIENT}
    if project is not None:
        env[PROJECT_VARIABLE] = project
    if wait is not None:
        env["HOOK_LOCK_WAIT"] = str(wait)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd, input=stdin)


def run(event, workspace, session="abc", **options):
    return call(event, "--workspace", workspace, "--session", session, project=workspace, **options)


def refused(workspace):
    """Run the prompt of the reminder where the marker cannot be replaced, the same way on every system."""
    command = [sys.executable, "-I", "-c", REFUSED_REPLACE, HOOK, workspace]
    env = {name: value for name, value in os.environ.items() if name not in AMBIENT}
    env[PROJECT_VARIABLE] = workspace
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, cwd=workspace)


def document(event, session="abc", cwd=None):
    """Build the event document a harness passes on standard input."""
    names = {"start": "SessionStart", "prompt": "UserPromptSubmit", "stop": "Stop"}
    return json.dumps({"hook_event_name": names[event], "session_id": session, "cwd": cwd})


def marker_path(workspace, session="abc"):
    return os.path.join(workspace, "hooks", hashlib.sha256(session.encode()).hexdigest()[:12] + ".json")


def marker(workspace, session="abc"):
    """Read the marker of a session."""
    with open(marker_path(workspace, session), encoding="utf-8") as handle:
        return json.load(handle)


def write_marker(workspace, state, session="abc"):
    with open(marker_path(workspace, session), "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def age(workspace, seconds=1000):
    """Move the start and the last prompt of a session back in time, as after a long session."""
    state = marker(workspace)
    for name in ("started", "prompted"):
        if isinstance(state.get(name), (int, float)):
            state[name] -= seconds
    write_marker(workspace, state)


def touch(workspace, journal=LIGHTHOUSE, offset=-0.5):
    """Stamp the journal of an open row: half a second ago, or at another offset from now."""
    moment = time.time() + offset
    os.utime(os.path.join(workspace, "sessions", journal), (moment, moment))


def log_records(workspace):
    with open(os.path.join(workspace, "hooks", "log.jsonl"), encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def injected(result):
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


def delivered(result):
    """Return the whole document a hook printed for a harness."""
    return json.loads(result.stdout)["hookSpecificOutput"]


class Start(unittest.TestCase):
    def test_injects_the_workspace_state_and_logs_the_run(self):
        workspace = copy_fixtures(self)
        result = run("start", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(payload["hookEventName"], "SessionStart")
        self.assertIn("Active tasks: 2", payload["additionalContext"])
        self.assertIn("Open sessions: 2", payload["additionalContext"])
        marker_name = hashlib.sha256(b"abc").hexdigest()[:12] + ".json"
        self.assertEqual(set(os.listdir(os.path.join(workspace, "hooks"))), {"log.jsonl", marker_name})
        records = log_records(workspace)
        self.assertEqual([record["event"] for record in records], ["start"])
        self.assertTrue(records[0]["ok"])
        self.assertNotIn("abc", json.dumps(records), "the identifier is stored as a hash only")

    def test_the_summary_carries_the_setup_and_the_containers(self):
        workspace = copy_fixtures(self)
        script = os.path.join(os.path.dirname(workspace), "fake_engine.py")
        with open(script, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(
                "import os, sys\n"
                'if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine.down")):\n'
                '    sys.stderr.write("error during connect: the daemon is not running\\n")\n'
                "    sys.exit(1)\n"
                'print("forum-stand\\tUp 2 hours\\t0.0.0.0:8080->80/tcp")\n'
            )
        with open(os.path.join(workspace, "SETUP.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(
                '# Setup\n\n- engine: "%s" "%s"\n\n## common\n\n- docker desktop: started by hand\n'
                % (sys.executable.replace(os.sep, "/"), script.replace(os.sep, "/"))
            )
        text = injected(run("start", workspace))
        self.assertIn("Setup:    ", text)
        self.assertIn("  - docker desktop: started by hand", text)
        self.assertIn("Containers: 1 running, 0 stopped\n  forum-stand  Up 2 hours  0.0.0.0:8080->80/tcp", text)
        self.assertLess(text.index("Open sessions: 2"), text.index("Setup:    "))
        self.assertLess(text.index("Containers: 1"), text.index("Follow the protocol"))
        with open(os.path.join(os.path.dirname(script), "engine.down"), "w"):
            pass
        self.assertIn("Containers: the engine is installed but not running: error during connect: the daemon is not running", injected(run("start", workspace)))

    def test_no_setup_file_adds_nothing_to_the_summary(self):
        text = injected(run("start", copy_fixtures(self)))
        self.assertNotIn("Setup:", text)
        self.assertNotIn("Containers:", text)

    def test_a_setup_that_cannot_be_read_or_an_engine_that_cannot_be_run_still_reach_the_session(self):
        workspace = copy_fixtures(self)
        with open(os.path.join(workspace, "SETUP.md"), "wb") as handle:
            handle.write(b"\xff\xfe\x00bad")
        text = injected(run("start", workspace))
        self.assertIn("Setup:    cannot be read: cannot read", text)
        self.assertIn("Active tasks: 2", text)
        with open(os.path.join(workspace, "SETUP.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write('# Setup\n\n- engine: "%s"\n\n## common\n\n- a folder for an engine\n' % os.path.dirname(workspace).replace(os.sep, "/"))
        text = injected(run("start", workspace))
        self.assertIn("Containers: the engine could not be run: ", text)
        self.assertIn("  - a folder for an engine", text)
        self.assertIn("Active tasks: 2", text)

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

    def test_a_later_start_keeps_the_first_start_time_and_the_rows_that_wait(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        write_marker(workspace, {"started": 1000.0, "pending": ["lighthouse-check"]})
        run("start", workspace)
        self.assertEqual(marker(workspace), {"started": 1000.0, "pending": ["lighthouse-check"]})

    def test_an_old_marker_and_an_old_lock_are_removed_at_the_next_start(self):
        workspace = copy_fixtures(self)
        os.makedirs(os.path.join(workspace, "hooks"))
        old = time.time() - 40 * 86400
        for name in ("stale.json", "stale.json.lock"):
            path = os.path.join(workspace, "hooks", name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{}")
            os.utime(path, (old, old))
        run("start", workspace)
        self.assertEqual(set(os.listdir(os.path.join(workspace, "hooks"))), {"log.jsonl", marker_path(workspace).rsplit(os.sep, 1)[-1]})


class Stop(unittest.TestCase):
    """The end of a turn notes the open rows that changed; it prints nothing."""

    def test_notes_the_rows_that_changed_while_the_turn_ran(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        touch(workspace)
        result = run("stop", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(marker(workspace)["pending"], ["lighthouse-check"])
        self.assertEqual([log_records(workspace)[-1][name] for name in ("rows", "saved")], [1, True])

    def test_notes_nothing_while_no_open_row_was_touched(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        run("stop", workspace)
        self.assertEqual(marker(workspace)["pending"], [])
        self.assertEqual(log_records(workspace)[-1]["rows"], 0)

    def test_the_rows_of_several_turns_wait_together(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        age(workspace)
        touch(workspace, LIGHTHOUSE)
        run("stop", workspace)
        touch(workspace, BOREALIS)
        run("stop", workspace)
        self.assertEqual(marker(workspace)["pending"], ["borealis-start", "lighthouse-check"])

    def test_nothing_is_noted_without_a_start_in_the_same_session(self):
        workspace = copy_fixtures(self)
        result = run("stop", workspace)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(log_records(workspace)[-1]["reason"], "no start in this session")
        self.assertFalse(os.path.exists(marker_path(workspace)))

    def test_a_journal_stamped_ahead_of_the_clock_is_not_a_change(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        age(workspace)
        touch(workspace, offset=300)
        run("stop", workspace)
        self.assertEqual(marker(workspace)["pending"], [])

    def test_waits_for_the_lock_and_gives_up_without_writing(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        touch(workspace)
        with open(marker_path(workspace) + ".lock", "w", encoding="utf-8"):
            pass
        result = run("stop", workspace, wait=0.2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(marker(workspace).get("pending", []), [], "a run that gave up changes nothing")
        self.assertIs(log_records(workspace)[-1]["saved"], False)

    def test_a_lock_left_behind_by_a_dead_run_is_broken(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        touch(workspace)
        lock = marker_path(workspace) + ".lock"
        with open(lock, "w", encoding="utf-8"):
            pass
        old = time.time() - 60
        os.utime(lock, (old, old))
        run("stop", workspace)
        self.assertEqual(marker(workspace)["pending"], ["lighthouse-check"])
        self.assertFalse(os.path.exists(lock))


class Prompt(unittest.TestCase):
    """The reminder reaches the session at its first prompt after a turn changed an open row."""

    def test_reminds_once_and_names_the_rows(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        self.assertEqual(run("prompt", workspace).stdout, "", "nothing changed before the first prompt")
        age(workspace)
        touch(workspace)
        run("stop", workspace)
        payload = delivered(run("prompt", workspace))
        self.assertEqual(payload["hookEventName"], "UserPromptSubmit")
        self.assertIn("1 row(s) of the session registry are open", payload["additionalContext"])
        self.assertIn("lighthouse-check", payload["additionalContext"])
        self.assertNotIn("pending", marker(workspace))
        run("stop", workspace)  # a quiet turn
        self.assertEqual(run("prompt", workspace).stdout, "", "the same change is not told twice")

    def test_stays_silent_when_no_turn_changed_an_open_row(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        run("stop", workspace)
        self.assertEqual(run("prompt", workspace).stdout, "")

    def test_a_change_older_than_the_previous_prompt_is_not_counted(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        touch(workspace)
        run("prompt", workspace)
        run("stop", workspace)
        self.assertEqual(run("prompt", workspace).stdout, "")

    def test_without_a_prompt_before_it_the_turn_begins_at_the_start_of_the_session(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        age(workspace)
        touch(workspace)
        run("stop", workspace)
        self.assertIn("lighthouse-check", delivered(run("prompt", workspace))["additionalContext"])

    def test_nothing_is_written_without_a_start_in_the_same_session(self):
        workspace = copy_fixtures(self)
        result = run("prompt", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(os.path.exists(marker_path(workspace)))

    def test_reads_the_session_from_the_event_document(self):
        workspace = copy_fixtures(self)
        call("start", "--workspace", workspace, "--session", "-", cwd=workspace, stdin=document("start", cwd=workspace))
        age(workspace)
        touch(workspace)
        call("stop", "--workspace", workspace, "--session", "-", cwd=workspace, stdin=document("stop", cwd=workspace))
        result = call("prompt", "--workspace", workspace, "--session", "-", cwd=workspace, stdin=document("prompt", cwd=workspace))
        self.assertIn("lighthouse-check", injected(result))

    def test_a_row_closed_before_the_reminder_is_left_out(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        touch(workspace)
        run("stop", workspace)
        registry = os.path.join(workspace, "sessions", "INDEX.md")
        with open(registry, encoding="utf-8") as handle:
            text = handle.read()
        with open(registry, "w", encoding="utf-8") as handle:
            handle.write(text.replace("| in progress |", "| completed |"))
        result = run("prompt", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(log_records(workspace)[-1]["delivered"], 0)

    def test_the_reminder_waits_when_the_marker_cannot_be_written(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        touch(workspace)
        run("stop", workspace)
        # a read-only marker refuses the write on one system only; a refused replacement does so on every one
        result = refused(workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIs(log_records(workspace)[-1]["saved"], False)
        self.assertEqual(marker(workspace)["pending"], ["lighthouse-check"])
        self.assertIn("lighthouse-check", delivered(run("prompt", workspace))["additionalContext"])

    def test_the_reminder_comes_back_when_it_cannot_be_printed(self):
        workspace = copy_fixtures(self)
        run("start", workspace)
        run("prompt", workspace)
        age(workspace)
        touch(workspace)
        run("stop", workspace)
        with tempfile.TemporaryDirectory() as folder:
            runner = os.path.join(folder, "closed_stdout.py")
            with open(runner, "w", encoding="utf-8") as handle:
                handle.write(CLOSED_STDOUT)
            # the runner takes the hook and the workspace as its own arguments
            command = [sys.executable, "-I", runner, HOOK, workspace]
            env = {name: value for name, value in os.environ.items() if name not in AMBIENT}
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, cwd=workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker(workspace)["pending"], ["lighthouse-check"])
        self.assertIn("lighthouse-check", delivered(run("prompt", workspace))["additionalContext"])


class OnlyInTheWorkspace(unittest.TestCase):
    """The hook is declared once for a harness and acts only in the sessions of its workspace."""

    def test_silent_in_a_session_of_another_workspace(self):
        workspace = copy_fixtures(self)
        other = os.path.join(tempfile.gettempdir(), "another-project")
        for event in ("start", "stop", "prompt"):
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


class AnyWorkspace(unittest.TestCase):
    """Without ``--workspace`` the hook serves the nearest workspace above the session."""

    def plain(self, event, directory, **options):
        """Run the hook the way a harness does when its rule names no workspace."""
        return call(event, "--session", "abc", project=directory, **options)

    def test_a_session_in_the_workspace_is_served(self):
        workspace = copy_fixtures(self)
        result = self.plain("start", workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "ZCODE_PROJECT_DIR")
        self.assertTrue(os.path.exists(marker_path(workspace)))

    def test_a_session_in_a_project_below_the_workspace_is_served_by_that_workspace(self):
        workspace = copy_fixtures(self)
        deep = os.path.join(workspace, "site", "src")
        os.makedirs(deep)
        result = self.plain("start", deep)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertTrue(os.path.exists(marker_path(workspace)))
        self.assertFalse(os.path.exists(os.path.join(deep, "hooks")))

    def test_the_nearest_workspace_wins(self):
        outer = copy_fixtures(self)
        inner = os.path.join(outer, "inner")
        shutil.copytree(os.path.join(FIXTURES, "workspace"), inner)
        result = self.plain("start", inner)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(marker_path(inner)))
        self.assertFalse(os.path.exists(os.path.join(outer, "hooks")), "the workspace above is left alone")

    def test_a_folder_with_only_part_of_the_files_is_not_a_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "STATUS.md"), "w", encoding="utf-8") as handle:
                handle.write("# Not a workspace\n")
            os.makedirs(os.path.join(folder, "sessions"))
            with open(os.path.join(folder, "sessions", "INDEX.md"), "w", encoding="utf-8") as handle:
                handle.write("# Rows\n")
            result = self.plain("start", folder)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertFalse(os.path.exists(os.path.join(folder, "hooks")))

    def test_a_session_outside_every_workspace_stays_silent(self):
        with tempfile.TemporaryDirectory() as folder:
            for event in ("start", "stop", "prompt"):
                result = self.plain(event, folder)
                self.assertEqual(result.stdout, "", event)
            self.assertFalse(os.path.exists(os.path.join(folder, "hooks")))

    def test_the_directory_of_the_event_document_is_used_to_find_the_workspace(self):
        workspace = copy_fixtures(self)
        deep = os.path.join(workspace, "site")
        os.makedirs(deep)
        result = call("start", "--session", "-", cwd=tempfile.gettempdir(), stdin=document("start", cwd=deep))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "stdin:cwd")
        self.assertTrue(os.path.exists(marker_path(workspace)))

    def test_the_reminder_reaches_the_session_the_same_way(self):
        workspace = copy_fixtures(self)
        deep = os.path.join(workspace, "site")
        os.makedirs(deep)
        self.plain("start", deep)
        age(workspace)
        touch(workspace)
        self.assertEqual(self.plain("stop", deep).stdout, "")
        self.assertIn("lighthouse-check", injected(self.plain("prompt", deep)))


class EventDocument(unittest.TestCase):
    """A harness that passes the event as a document on standard input is served with ``--session -``."""

    OUTSIDE = tempfile.gettempdir()  # a directory that exists and lies outside every test workspace

    def test_the_session_and_its_directory_come_from_the_document(self):
        workspace = copy_fixtures(self)
        result = call("start", "--workspace", workspace, "--session", "-", cwd=self.OUTSIDE, stdin=document("start", cwd=workspace))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", injected(result))
        self.assertEqual(log_records(workspace)[0]["project"], "stdin:cwd")
        self.assertTrue(os.path.exists(marker_path(workspace)))

    def test_a_session_of_another_workspace_stays_silent(self):
        workspace = copy_fixtures(self)
        for event in ("start", "stop", "prompt"):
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


class NeverFails(unittest.TestCase):
    """Every path a harness can reach ends with code 0 and no output."""

    def test_a_wrong_argument_or_a_help_request_exits_zero_and_prints_nothing(self):
        workspace = copy_fixtures(self)
        for arguments in (("start", "--no-such-option"), (), ("later",), ("stop", "--help")):
            with self.subTest(arguments=arguments):
                result = call(*(arguments + ("--workspace", workspace)), project=workspace)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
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


class Launcher(unittest.TestCase):
    """The launcher that ``init`` writes into a workspace runs the reminder for a rule that names it."""

    def launcher(self, workspace):
        """Write the launcher into a workspace, the way the kit does, and return its path."""
        kit = os.path.join(ROOT, "tools", "workspace.py")
        command = [sys.executable, "-I", kit, "init", workspace]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return os.path.join(workspace, ".agents", "hooks", "hook.py")

    def test_the_launcher_runs_the_hook_and_passes_the_arguments_on(self):
        workspace = copy_fixtures(self)
        script = self.launcher(workspace)
        first = run("start", workspace)
        second = call("start", "--workspace", workspace, "--session", "abc", project=workspace, script=script)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, first.stdout)
        self.assertEqual([record["event"] for record in log_records(workspace)], ["start", "start"])
        self.assertTrue(log_records(workspace)[-1]["ok"])
        age(workspace)
        touch(workspace)
        call("stop", "--workspace", workspace, "--session", "abc", project=workspace, script=script)
        reminder = call("prompt", "--workspace", workspace, "--session", "abc", project=workspace, script=script)
        self.assertEqual(reminder.returncode, 0, reminder.stderr)
        self.assertEqual([record["event"] for record in log_records(workspace)], ["start", "start", "stop", "prompt"])
        self.assertIn("lighthouse-check", injected(reminder))

    def test_the_launcher_reads_the_session_from_the_event_document(self):
        workspace = copy_fixtures(self)
        script = self.launcher(workspace)
        direct = call("start", "--workspace", workspace, "--session", "-", project=workspace, stdin=document("start"))
        result = call("start", "--workspace", workspace, "--session", "-", project=workspace, script=script, stdin=document("start"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, direct.stdout)
        self.assertIn("Active tasks: 2", injected(result))
        records = log_records(workspace)
        self.assertEqual([record["event"] for record in records], ["start", "start"])
        self.assertEqual(records[1]["project"], records[0]["project"])
        self.assertTrue(marker(workspace))

    def test_a_missing_hook_makes_the_launcher_silent(self):
        workspace = copy_fixtures(self)
        script = self.launcher(workspace)
        with open(script, encoding="utf-8") as handle:
            text = handle.read()
        with open(script, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace('HOOK = "', 'HOOK = "/gone/before/', 1))
        for arguments in (("start", "--session", "abc"), ("prompt", "--session", "abc"), ("stop", "--session", "-")):
            with self.subTest(arguments=arguments):
                result = call(*(arguments + ("--workspace", workspace)), project=workspace, script=script, stdin=document("start"))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "")
        self.assertFalse(os.path.exists(os.path.join(workspace, "hooks")))


if __name__ == "__main__":
    unittest.main()
