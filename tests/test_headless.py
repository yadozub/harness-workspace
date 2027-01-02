"""Checks of the headless handoff: the selection a new session gets, and a run through a fake entry.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "headless.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import headless  # noqa: E402  — the tool itself, for its way of opening the session storage and of ending a run

PLAN = {"providerId": "account:plan-of-the-test", "modelId": "model-a", "options": {"reasoningLevel": "high"}}
GLOBAL = {"providerId": "account:plan-of-the-test", "modelId": "model-b", "options": {"reasoningLevel": "max"}}
START_EVENT = "bootstrap.app.startup.runtime_config.completed"
DELAY = 5  # seconds until a process the entry started writes its marker, if it is running still
THE_SYSTEM = "nt"  # os.name of the system where the entry is put into a job; elsewhere it starts a session of its own
WARNINGS = ("-W", "always::ResourceWarning")  # with it the interpreter prints every file left open, and that spoils the message of the tool

# A stand-in for the bundled entry: it answers with the document the entry prints, writes what it was given to a record
# and, when asked, a line of the log of the application; the test tells it what to do through the environment.
# It may start a process first, and it may sleep before it writes the record: a run that ends it early leaves no record.
# It is run by the interpreter of the test itself, through --runtime.
FAKE_ENTRY = '''
import json, os, subprocess, sys, time

args = sys.argv[1:]
if os.environ.get("FAKE_ENTRY_FAIL"):
    sys.stderr.write("noise of the entry" + chr(10) + "Error: " + os.environ["FAKE_ENTRY_FAIL"] + " (traceId: 0)" + chr(10))
    sys.exit(1)
if os.environ.get("FAKE_ENTRY_CHILD"):
    # a process the entry starts: it writes its marker after FAKE_ENTRY_CHILD_DELAY seconds and ends. With
    # FAKE_ENTRY_CHILD_PIPES "inherit" it keeps the output of the entry, with anything else it writes nowhere.
    # FAKE_ENTRY_CHILD_ORPHAN puts a process in between which ends at once; FAKE_ENTRY_CHILD_ESCAPE makes it start a
    # session of its own, where the system has sessions.
    output = None if os.environ.get("FAKE_ENTRY_CHILD_PIPES") == "inherit" else subprocess.DEVNULL
    command = [sys.executable, "-I", os.environ["FAKE_ENTRY_CHILD_SCRIPT"]] + (["orphan"] if os.environ.get("FAKE_ENTRY_CHILD_ORPHAN") else [])
    subprocess.Popen(command, stdout=output, stderr=output, start_new_session=bool(os.environ.get("FAKE_ENTRY_CHILD_ESCAPE")))
if os.environ.get("FAKE_ENTRY_EXIT"):
    sys.exit(0)
if os.environ.get("FAKE_ENTRY_SLEEP"):
    time.sleep(float(os.environ["FAKE_ENTRY_SLEEP"]))
with open(os.environ["FAKE_ENTRY_RECORD"], "w", encoding="utf-8") as handle:
    json.dump({"args": args, "kept": sorted(name for name in os.environ if name.startswith("ZCODE_"))}, handle)
session = os.environ.get("FAKE_ENTRY_SESSION", "sess_fake")
os.makedirs(os.environ["FAKE_ENTRY_LOG_DIR"], exist_ok=True)

def line(record):
    with open(os.path.join(os.environ["FAKE_ENTRY_LOG_DIR"], "zcode-" + time.strftime("%Y-%m-%d") + ".jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + chr(10))

served = os.environ.get("FAKE_ENTRY_SERVE")
if served:
    provider, model = served.split("/", 1)
    line({"sessionId": "sess_another", "event": "model.request.completed", "context": {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}})
    line({"sessionId": session, "event": "model.request.completed", "context": {"querySource": "title", "providerId": "account:other", "modelId": "model-x"}})
    line({"sessionId": session, "event": "model.request.completed", "context": {"querySource": "main_turn", "providerId": provider, "modelId": model}})
    # a record that only names the event in another field is not a completed turn
    line({"sessionId": session, "event": "model.request.started", "message": "model.request.completed", "context": {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}})
mode = os.environ.get("FAKE_ENTRY_MODE")
if mode:
    line({"sessionId": session, "event": "bootstrap.app.startup.runtime_config.completed", "context": {"mode": mode, "stage": "resolve_runtime_config"}})
answer = {"response": os.environ.get("FAKE_ENTRY_ANSWER", "An answer of the stand-in"), "usage": {}, "projection": {}}
if os.environ.get("FAKE_ENTRY_ANSWER_RAW"):
    answer["response"] = json.loads(os.environ["FAKE_ENTRY_ANSWER_RAW"])
if os.environ.get("FAKE_ENTRY_SESSION_RAW"):
    # FAKE_ENTRY_SESSION_RAW is put in place of the identifier as it is written: a number, null, a list; "(absent)" leaves the key out
    raw = os.environ["FAKE_ENTRY_SESSION_RAW"]
    document = json.dumps(answer) if raw == "(absent)" else '{"sessionId": ' + raw + ", " + json.dumps(answer)[1:]
else:
    document = json.dumps(dict(answer, sessionId=session))
sys.stdout.write(document + chr(10))
sys.stderr.write("Built-in bundle skipped (not due)" + chr(10))
'''

# The process the stand-in starts when asked to: it waits, writes its marker and ends. With the argument "orphan" it starts
# another copy of itself and ends at once, so that the process of the marker is no child of the entry.
FAKE_CHILD = '''
import os, subprocess, sys, time

if len(sys.argv) > 1 and sys.argv[1] == "orphan":
    subprocess.Popen([sys.executable, "-I", __file__])
    sys.exit(0)
time.sleep(float(os.environ.get("FAKE_ENTRY_CHILD_DELAY", "5")))
with open(os.environ["FAKE_ENTRY_CHILD"], "w", encoding="utf-8") as handle:
    handle.write("the process the entry started went on")
'''


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def bytes_of(path):
    with open(path, "rb") as handle:
        return handle.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def call(*args, env=None, timeout=None, flags=()):
    """The tool run by the interpreter of the test; flags go to the interpreter, as a filter of its warnings."""
    command = [sys.executable, "-I", *flags, TOOL] + list(args)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, timeout=timeout)


def log_line(session_id, event, context, folder):
    """A line of the log of the application, for the current day."""
    path = os.path.join(folder, "zcode-%s.jsonl" % time.strftime("%Y-%m-%d"))
    write(path, text_of(path) if os.path.exists(path) else "")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"sessionId": session_id, "event": event, "context": context}) + "\n")


def add_entries(path, rows):
    """Rows of (session, type, created, data) into a session storage that exists; data may be any value the column takes."""
    connection = sqlite3.connect(path)
    connection.executemany("insert into session_entry values (?, ?, ?, ?, ?, ?)",
                           [("entry-%s-%d" % (session, number), session, kind, created, created, data) for number, (session, kind, created, data) in enumerate(rows)])
    connection.commit()
    connection.close()


def session_store(path, rows):
    """A session storage of the application with the columns the tool reads: rows of (session, type, created, data)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("create table session_entry (id text primary key, session_id text, type text, time_created integer, time_updated integer, data text)")
    connection.close()
    add_entries(path, rows)


class Selection(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="hw-headless-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.cwd = os.path.join(self.folder, "a project", "space")
        os.makedirs(self.cwd)
        self.settings = os.path.join(self.folder, "setting.json")
        self.config = os.path.join(self.folder, "provider_config.json")
        write(self.config, json.dumps({"schemaVersion": 1, "config": {}}))

    def select(self, settings):
        write(self.settings, json.dumps(settings) if isinstance(settings, dict) else settings)
        return call("select", "--cwd", self.cwd, "--settings", self.settings, "--provider-config", self.config)

    def test_the_selection_of_the_workspace_wins_and_keeps_its_options(self):
        result = self.select({"currentModelSelection": GLOBAL, "currentModelSelectionByWorkspace": {self.cwd: PLAN}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the workspace)')

    def test_a_workspace_without_its_own_selection_takes_the_global_one(self):
        result = self.select({"currentModelSelection": GLOBAL, "currentModelSelectionByWorkspace": {os.path.join(self.folder, "elsewhere"): PLAN}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'account:plan-of-the-test/model-b, options: {"reasoningLevel": "max"} (the global selection)')

    def test_the_key_of_the_workspace_is_read_with_either_separator_and_letter_case(self):
        key = self.cwd.replace(os.sep, os.altsep) if os.altsep else self.cwd + os.sep
        key = key.upper() if os.name == "nt" else key
        result = self.select({"currentModelSelection": GLOBAL, "currentModelSelectionByWorkspace": {key: PLAN}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the workspace)')

    def test_a_selection_without_a_model_is_not_taken(self):
        result = self.select({"currentModelSelection": {"providerId": "account:plan-of-the-test"}, "currentModelSelectionByWorkspace": {self.cwd: "chosen"}})
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("no model is selected for %s" % self.cwd, result.stderr)
        self.assertIn("a provider or a model is not chosen at random", result.stderr)
        self.assertNotIn("traceId", result.stderr)

    def test_without_any_selection_the_configured_default_is_named(self):
        write(self.config, json.dumps({"schemaVersion": 1, "defaultModelSelection": PLAN, "config": {}}))
        result = self.select({"currentModelSelectionByWorkspace": {}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the configured default)')

    def test_with_no_selection_anywhere_the_error_says_that_one_is_required(self):
        result = self.select({"currentModelSelectionByWorkspace": {}})
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("no model is selected for %s" % self.cwd, result.stderr)
        self.assertIn("Select a model in the application for the workspace or globally, or configure a default", result.stderr)
        os.remove(self.config)
        result = self.select({"currentModelSelectionByWorkspace": {}})
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_an_unreadable_or_broken_file_ends_with_code_2(self):
        result = call("select", "--cwd", self.cwd, "--settings", os.path.join(self.folder, "absent.json"), "--provider-config", self.config)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("the settings of the application cannot be read", result.stderr)
        result = self.select("{not json")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("the settings of the application does not hold JSON", result.stderr)

    def test_the_selection_is_printed_as_one_document(self):
        write(self.settings, json.dumps({"currentModelSelection": GLOBAL}))
        result = call("select", "--cwd", self.cwd, "--settings", self.settings, "--provider-config", self.config, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"selection": GLOBAL, "source": "the global selection"})


class RunFixture:
    """A folder for the run, a fake entry, the process it can start, a log folder, a session storage and the environment of a plain shell."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="hw-headless-run-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.cwd = os.path.join(self.folder, "space")
        os.makedirs(self.cwd)
        self.settings = os.path.join(self.folder, "setting.json")
        self.config = os.path.join(self.folder, "provider_config.json")
        write(self.config, json.dumps({"schemaVersion": 1, "config": {}}))
        self.record = os.path.join(self.folder, "record.json")
        self.logs = os.path.join(self.folder, "log")
        self.store = os.path.join(self.folder, "db.sqlite")
        self.entry = os.path.join(self.folder, "entry.py")
        self.child = os.path.join(self.folder, "child.py")
        write(self.entry, FAKE_ENTRY)
        write(self.child, FAKE_CHILD)
        # the environment of a plain shell: a session of the application that runs the test adds its own variables
        self.env = {name: value for name, value in os.environ.items() if not name.upper().startswith("ZCODE_")}
        self.env.update({"FAKE_ENTRY_RECORD": self.record, "FAKE_ENTRY_LOG_DIR": self.logs,
                         "ZCODE_SESSION_ID": "sess_of_the_calling_session", "ZCODE_DATA_BASE_DIR": self.folder, "ZCODE_OFFICIAL_ENDPOINT_TOKEN": "a-value-of-the-test"})
        for name in list(self.env):
            if name.startswith("FAKE_ENTRY_") and name not in ("FAKE_ENTRY_RECORD", "FAKE_ENTRY_LOG_DIR"):
                self.env.pop(name)
        self.chosen = {"currentModelSelection": GLOBAL, "currentModelSelectionByWorkspace": {self.cwd: PLAN}}

    def run_tool(self, *arguments, settings=None, timeout=None, raw=None, flags=()):
        write(self.settings, raw if raw is not None else json.dumps(self.chosen if settings is None else settings))
        return call("run", self.entry, "--runtime", sys.executable, "--cwd", self.cwd, "--settings", self.settings,
                    "--provider-config", self.config, "--log-dir", self.logs, "--session-db", self.store, *arguments, env=self.env, timeout=timeout, flags=flags)

    def arguments(self, *arguments):
        return headless.command_line().parse_args(["run", self.entry, "--runtime", sys.executable, "--cwd", self.cwd, "--settings", self.settings,
                                             "--provider-config", self.config, "--log-dir", self.logs, "--session-db", self.store, *arguments])

    def run_in_process(self, *arguments):
        """A run of the tool inside this process, so that its calls can be watched: its result, or the error it ends with."""
        write(self.settings, json.dumps(self.chosen))
        with mock.patch.dict(os.environ, self.env):
            try:
                return headless.run(self.arguments(*arguments)), None
            except headless.HeadlessError as error:
                return None, error

    def recorded(self):
        return json.loads(text_of(self.record))

    def store_selection(self, selection, session="sess_stored", created=1):
        session_store(self.store, [(session, "runtime/model_selection", created, json.dumps({"modelSelection": selection}))])

    def started(self, **options):
        """The marker a process the entry starts writes after its delay, with the options of the stand-in for it set."""
        marker = os.path.join(self.folder, "marker-%d.txt" % len([name for name in os.listdir(self.folder) if name.startswith("marker-")]))
        self.env.update({"FAKE_ENTRY_CHILD": marker, "FAKE_ENTRY_CHILD_SCRIPT": self.child, "FAKE_ENTRY_CHILD_DELAY": str(DELAY)}, **options)
        return marker

    def ended_at_the_limit(self, marker, *arguments, flags=WARNINGS):
        """A run at a limit of one second with a process the entry started; how long the tool took and whether the marker came."""
        began = time.time()
        result = self.run_tool("--prompt", "Take your time.", "--timeout", "1", *arguments, timeout=DELAY + 20, flags=flags)
        took = time.time() - began
        time.sleep(max(0, began + DELAY + 1.5 - time.time()))
        return result, took, os.path.exists(marker)

    @contextlib.contextmanager
    def watched(self, *names):
        """The calls made through the named functions of the system while the block runs, each as its name, its arguments and its result."""
        calls, real = [], {name: getattr(headless.kernel32, name) for name in names}
        for name in names:
            def noting(*arguments, name=name):
                result = real[name](*arguments)
                calls.append((name, arguments, result))
                return result
            setattr(headless.kernel32, name, noting)
        try:
            yield calls
        finally:
            for name in names:
                setattr(headless.kernel32, name, real[name])


class Run(RunFixture, unittest.TestCase):
    def test_a_new_session_is_run_with_the_selection_and_verified_by_the_log(self):
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-a"
        result = self.run_tool("--prompt", "Which model answers?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Selection: account:plan-of-the-test/model-a, options: {\"reasoningLevel\": \"high\"} (the workspace)", result.stdout)
        self.assertIn("Session:   sess_fake", result.stdout)
        self.assertIn("Served by: account:plan-of-the-test/model-a", result.stdout)
        self.assertIn("An answer of the stand-in", result.stdout)
        self.assertIn("Built-in bundle skipped (not due)", result.stderr)
        given = self.recorded()
        self.assertEqual(given["args"][:7], ["--prompt", "Which model answers?", "--cwd", self.cwd, "--mode", "plan", "--json"])
        self.assertEqual(given["args"][7:], ["--disallowed-tools", "Bash,Edit,Write"])

    def test_another_model_in_the_log_ends_with_code_5(self):
        self.env["FAKE_ENTRY_SERVE"] = "account:other/model-x"
        result = self.run_tool("--prompt", "Which model answers?")
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn('the turn was served by account:other/model-x and not by the selection account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the workspace)', result.stderr)
        self.assertIn("chosen at random", result.stderr)

    def test_only_the_log_lines_of_the_session_and_of_its_main_turns_count(self):
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-a"
        # a completed turn of a session whose identifier holds this one, as text, is not a turn of this session
        log_line("sess_fake_of_another_run", "model.request.completed", {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}, self.logs)
        result = self.run_tool("--prompt", "Which model answers?", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        document = json.loads(result.stdout)
        self.assertEqual(document["served"], {"providerId": "account:plan-of-the-test", "modelId": "model-a"})
        self.assertEqual(document["selection"], PLAN)
        self.assertEqual(document["source"], "the workspace")
        self.assertEqual((document["current"], document["currentSource"], document["stored"]), (None, None, None))

    def test_a_record_that_names_the_event_in_another_field_is_not_a_completed_turn(self):
        # the log of the day holds one line of the session: the event is named in a message, not as its event
        log_line("sess_fake", "model.request.started", {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x", "message": "model.request.completed"}, self.logs)
        result = self.run_tool("--prompt", "Which model answers?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Served by: not found in the log of the application", result.stdout)

    def test_the_variables_of_a_session_are_dropped_and_the_names_of_files_are_kept(self):
        result = self.run_tool("--prompt", "Which model answers?", "--resume", "sess_fake")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["kept"], ["ZCODE_DATA_BASE_DIR"])
        self.assertEqual(self.recorded()["args"][7:9], ["--resume", "sess_fake"])

    def test_the_writing_tools_stay_only_when_asked_and_the_mode_follows_the_argument(self):
        result = self.run_tool("--prompt", "Which model answers?", "--allow-tools", "--mode", "yolo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["args"][5], "yolo")
        self.assertNotIn("--disallowed-tools", self.recorded()["args"])
        self.assertIn("Tools:     the shell and the writing tools are kept, also for a subagent (--allow-tools): nothing here keeps the run read-only", result.stdout)

    def test_a_failed_entry_ends_with_code_6_and_its_own_message(self):
        self.env["FAKE_ENTRY_FAIL"] = "Select a model before sending a message"
        result = self.run_tool("--prompt", "Which model answers?")
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertIn("the entry ended with code 1: Error: Select a model before sending a message", result.stderr)
        self.env["FAKE_ENTRY_FAIL"] = "No model selection for the headless prompt, and the credentials of the application cannot be read: locked"
        result = self.run_tool("--prompt", "Which model answers?")
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertIn("the credentials of the application cannot be read: locked", result.stderr)

    def test_without_a_selection_nothing_is_started(self):
        result = self.run_tool("--prompt", "Which model answers?", settings={"currentModelSelectionByWorkspace": {}})
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertFalse(os.path.exists(self.record), "the entry was started")
        self.assertIn("a provider or a model is not chosen at random", result.stderr)

    def test_a_prompt_may_come_from_a_file_and_resume_and_continue_do_not_go_together(self):
        brief = os.path.join(self.folder, "brief.md")
        write(brief, "A brief of the test")
        result = self.run_tool("--file", brief)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["args"][1], "A brief of the test")
        os.remove(self.record)
        result = self.run_tool("--prompt", "x", "--resume", "sess_fake", "--continue")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertFalse(os.path.exists(self.record), "the entry was started")

    def test_an_answer_outside_ascii_reaches_the_caller_as_utf8(self):
        # an interpreter started isolated takes the locale of the system for a pipe: the tool names the encoding itself
        self.env["FAKE_ENTRY_ANSWER"] = "Réponse du décor — ответ стенда — 回答"
        result = self.run_tool("--prompt", "Answer in your own words.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip().endswith(self.env["FAKE_ENTRY_ANSWER"]), result.stdout)
        self.assertEqual(json.loads(self.run_tool("--prompt", "Answer in your own words.", "--json").stdout)["response"], self.env["FAKE_ENTRY_ANSWER"])


class Permission(RunFixture, unittest.TestCase):
    def test_the_mode_asked_and_the_mode_recorded_are_printed_both_when_they_are_the_same(self):
        self.env["FAKE_ENTRY_MODE"] = "plan"
        result = self.run_tool("--prompt", "Which mode is this?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Permission: asked plan; recorded plan, the mode the application configured the session with", result.stdout)
        self.assertIn("Tools:     the shell and the writing tools are removed, also for a subagent: the run is read-only", result.stdout)
        self.assertIn("Limit:     900 seconds for the entry", result.stdout)
        self.assertNotIn("mode is not verified", result.stdout)
        result = self.run_tool("--prompt", "Which mode is this?", "--json")
        self.assertEqual(json.loads(result.stdout)["permission"], {"asked": "plan", "recorded": "plan"})
        self.assertEqual((json.loads(result.stdout)["writingTools"], json.loads(result.stdout)["timeoutSeconds"]), ("removed", 900))

    def test_without_a_record_in_the_log_the_report_says_that_the_mode_is_not_verified(self):
        result = self.run_tool("--prompt", "Which mode is this?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Permission: asked plan; not recorded in the log of the application, so the mode is not verified. "
                      "The shell and the writing tools are removed, also for a subagent: the run is read-only", result.stdout)
        self.assertNotIn("recorded plan", result.stdout)
        result = self.run_tool("--prompt", "Which mode is this?", "--allow-tools", "--json")
        self.assertEqual(json.loads(result.stdout)["permission"], {"asked": "plan", "recorded": None})
        result = self.run_tool("--prompt", "Which mode is this?", "--allow-tools")
        self.assertIn("not verified. The shell and the writing tools are kept, also for a subagent (--allow-tools): nothing here keeps the run read-only", result.stdout)

    def test_another_mode_recorded_ends_with_code_8_and_says_what_kept_the_run_read_only(self):
        self.env["FAKE_ENTRY_MODE"] = "yolo"
        result = self.run_tool("--prompt", "Which mode is this?")
        self.assertEqual(result.returncode, 8, result.stderr)
        self.assertIn("the application configured the session with the mode yolo and not with the mode plan given: the mode given is not what the session received. "
                      "The shell and the writing tools were removed, so the run stayed read-only in that mode.", result.stderr)
        self.assertNotIn("Answer:", result.stdout)
        self.assertIn("--disallowed-tools", self.recorded()["args"])

    def test_another_mode_recorded_with_the_tools_kept_says_what_the_session_could_do(self):
        self.env["FAKE_ENTRY_MODE"] = "yolo"
        result = self.run_tool("--prompt", "Which mode is this?", "--allow-tools", "--mode", "plan")
        self.assertEqual(result.returncode, 8, result.stderr)
        self.assertIn("The shell and the writing tools were kept (--allow-tools), so the session, and a subagent it started, could act in that mode.", result.stderr)
        self.assertNotIn("--disallowed-tools", self.recorded()["args"])

    def test_the_mode_of_the_last_start_of_the_session_counts(self):
        self.env["FAKE_ENTRY_MODE"] = "plan"
        log_line("sess_fake", START_EVENT, {"mode": "yolo", "stage": "resolve_runtime_config"}, self.logs)
        result = self.run_tool("--prompt", "Which mode is this?", "--resume", "sess_fake")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Permission: asked plan; recorded plan", result.stdout)
        os.remove(self.record)
        self.env["FAKE_ENTRY_MODE"] = "yolo"
        result = self.run_tool("--prompt", "Which mode is this?", "--resume", "sess_fake")
        self.assertEqual(result.returncode, 8, result.stderr)

    def test_a_record_of_another_session_or_in_another_field_is_not_the_mode(self):
        log_line("sess_another", START_EVENT, {"mode": "yolo"}, self.logs)
        log_line("sess_fake_of_another_run", START_EVENT, {"mode": "yolo"}, self.logs)  # its identifier holds the other one, as text
        log_line("sess_fake", "bootstrap.app.startup.started", {"message": START_EVENT, "mode": "yolo"}, self.logs)
        log_line("sess_fake", START_EVENT, {"stage": "resolve_runtime_config", "mode": ""}, self.logs)
        result = self.run_tool("--prompt", "Which mode is this?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("not recorded in the log of the application, so the mode is not verified", result.stdout)

    def test_a_mode_the_entry_does_not_know_ends_with_code_6_and_its_message(self):
        self.env["FAKE_ENTRY_FAIL"] = "Unsupported --mode value: nonsense. Supported modes: build, edit, plan, yolo, guarded."
        result = self.run_tool("--prompt", "Which mode is this?", "--mode", "nonsense")
        self.assertEqual(result.returncode, 6, result.stderr)
        self.assertIn("the entry ended with code 1: Error: Unsupported --mode value: nonsense.", result.stderr)
        self.assertFalse(os.path.exists(self.record), "a failed entry left a record")


class Continued(RunFixture, unittest.TestCase):
    def test_a_resumed_session_keeps_its_stored_selection_and_a_difference_from_the_current_one_is_reported(self):
        self.store_selection(GLOBAL)
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-b"
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["args"][7:9], ["--resume", "sess_stored"])
        self.assertIn('Selection: account:plan-of-the-test/model-b, options: {"reasoningLevel": "max"} (stored in the session)', result.stdout)
        self.assertIn('Current:   account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the workspace); '
                      "it differs from the stored one, and the session keeps its own: the entry takes no model", result.stdout)
        self.assertIn("Served by: account:plan-of-the-test/model-b, the selection stored in the session", result.stdout)
        document = json.loads(self.run_tool("--prompt", "Go on.", "--resume", "sess_stored", "--json").stdout)
        self.assertEqual((document["selection"], document["source"], document["stored"]), (GLOBAL, "stored in the session", None))
        self.assertEqual((document["current"], document["currentSource"]), (PLAN, "the workspace"))

    def test_the_same_selection_stored_and_current_is_said_to_be_the_same(self):
        self.store_selection(dict(PLAN, options={"reasoningLevel": "low"}))
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-a"
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("(the workspace), the same as the stored one", result.stdout)
        self.assertNotIn("differs", result.stdout)

    def test_a_resumed_session_served_by_another_model_than_the_stored_one_ends_with_code_5(self):
        self.store_selection(GLOBAL)
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-a"  # the current selection, not the stored one
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn("the turn was served by account:plan-of-the-test/model-a and not by the selection stored in the session, "
                      'account:plan-of-the-test/model-b, options: {"reasoningLevel": "max"}: the model of the continued session changed. '
                      "This tool names no model to the entry, so the change was made elsewhere.", result.stderr)

    def test_when_the_storage_is_not_there_the_report_says_so_and_the_run_goes_on(self):
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-b"
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Selection: not exposed (the session storage of the application is not found); whether the session kept its selection is not known from the storage", result.stdout)
        self.assertIn("(the workspace); the stored selection is not exposed, so a difference is not known", result.stdout)
        self.assertIn("Served by: account:plan-of-the-test/model-b", result.stdout)
        self.assertNotIn("Answer:", result.stderr)
        document = json.loads(self.run_tool("--prompt", "Go on.", "--resume", "sess_stored", "--json").stdout)
        self.assertEqual((document["selection"], document["source"], document["stored"]), (None, "stored in the session", "the session storage of the application is not found"))

    def test_a_continued_session_served_by_the_current_selection_with_no_storage_is_not_an_error(self):
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-a"
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Served by: account:plan-of-the-test/model-a", result.stdout)

    def test_a_session_the_storage_holds_no_selection_for_is_said_so(self):
        self.store_selection(PLAN, session="sess_another_one")
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Selection: not exposed (the application holds no selection stored for this session)", result.stdout)

    def test_a_stored_record_that_is_not_an_object_is_reported_and_the_run_goes_on(self):
        # found by the review of the card: a record that is valid JSON and not an object stopped the tool
        session_store(self.store, [("sess_stored", "runtime/model_selection", 1, "null")])
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("Selection: not exposed (the record stored for this session is not an object); whether the session kept its selection is not known from the storage", result.stdout)
        self.assertIn("An answer of the stand-in", result.stdout)

    def test_a_continued_session_reads_the_stored_selection_by_the_session_the_entry_named(self):
        self.store_selection(GLOBAL)
        self.env["FAKE_ENTRY_SESSION"] = "sess_stored"
        result = self.run_tool("--prompt", "Go on.", "--continue")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["args"][7], "--continue")
        self.assertIn("(stored in the session)", result.stdout)
        self.assertIn("Session:   sess_stored", result.stdout)

    def test_a_continued_session_needs_no_current_selection(self):
        self.store_selection(GLOBAL)
        self.env["FAKE_ENTRY_SERVE"] = "account:plan-of-the-test/model-b"
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored", settings={"currentModelSelectionByWorkspace": {}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Current:   none is selected now", result.stdout)
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored", raw="{not json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Current:   the settings of the application cannot be read", result.stdout)

    def test_the_entry_naming_no_session_is_reported_and_nothing_is_looked_up(self):
        self.env["FAKE_ENTRY_SESSION"] = ""
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Session:   (not named by the entry)", result.stdout)
        self.assertIn("Served by: not found in the log of the application; the model is not verified", result.stdout)


ENDED = ("error: the entry did not end in 1 seconds and was ended with the processes it started. A process that left the tree on purpose may be running still. "
         "The session it started stays in the storage of the application with its turn not completed, where the application lists it; "
         "name more seconds with --timeout for a longer prompt.")
FOLLOWED = ("error: the entry did not end in 1 seconds and was ended with the processes that could be followed from it, since the system gave the run no job "
            "to hold them. A process that left the tree on purpose, or whose parent has ended, may be running still. "
            "The session it started stays in the storage of the application with its turn not completed, where the application lists it; "
            "name more seconds with --timeout for a longer prompt.")
ONLY_A_JOB = "the job of the system exists only where os.name is nt"
ONLY_A_SESSION = "a process is made a session of its own only where os.name is not nt"
NOT_AS_TEXT = "not looked up in the log of the application, since the session is not named as text"
NOT_ENDED = ("error: the entry did not end in 1 seconds and could not be ended: it may be running still, and so may be the processes it started. "
             "The session it started stays in the storage of the application, and its turn may go on.")


def noting(made):
    """The class of the library with every process it starts put into the list."""
    Base = subprocess.Popen

    class Noted(Base):
        def __init__(self, *arguments, **options):
            super().__init__(*arguments, **options)
            made.append(self)
    return Noted


class Tree(RunFixture, unittest.TestCase):
    """The limit ends the entry with the processes it started, and the tool is back at the limit."""

    def assertEndedAtTheLimit(self, result, took, message=ENDED):
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(result.stderr.strip(), message)
        self.assertEqual(result.stdout, "")
        self.assertLess(took, DELAY - 1, "the tool was held past the limit, by a process the entry started")
        self.assertFalse(os.path.exists(self.record), "the entry went on after its limit")

    def test_a_process_the_entry_started_is_ended_with_it_and_cannot_keep_its_output_open(self):
        # found by the review of the published card: the limit ended the entry alone and a process it started went on, and
        # where that process kept the output of the entry, the tool waited for it
        for pipes in ("inherit", "detached"):
            with self.subTest(pipes=pipes):
                marker = self.started(FAKE_ENTRY_CHILD_PIPES=pipes, FAKE_ENTRY_SLEEP="60")
                result, took, left = self.ended_at_the_limit(marker)
                self.assertEndedAtTheLimit(result, took)
                self.assertFalse(left, "a process the entry started, with its output %s, went on after the limit" % pipes)

    def test_a_process_whose_parent_has_ended_is_ended_too(self):
        marker = self.started(FAKE_ENTRY_CHILD_PIPES="inherit", FAKE_ENTRY_CHILD_ORPHAN="1", FAKE_ENTRY_SLEEP="60")
        result, took, left = self.ended_at_the_limit(marker)
        self.assertEndedAtTheLimit(result, took)
        self.assertFalse(left, "a process the entry started through a process which ended went on after the limit")

    def test_an_entry_that_ended_and_left_a_process_holding_its_output_does_not_hold_the_tool(self):
        marker = self.started(FAKE_ENTRY_CHILD_PIPES="inherit", FAKE_ENTRY_EXIT="1")
        result, took, left = self.ended_at_the_limit(marker)
        self.assertEndedAtTheLimit(result, took)
        self.assertFalse(left, "the process the entry left behind went on after the limit")

    @unittest.skipUnless(os.name != THE_SYSTEM, ONLY_A_SESSION)
    def test_a_process_that_starts_a_session_of_its_own_is_left_and_does_not_hold_the_tool(self):
        # the limit that is documented: the tree of the entry is its process group, and this process left it on purpose
        marker = self.started(FAKE_ENTRY_CHILD_PIPES="inherit", FAKE_ENTRY_CHILD_ESCAPE="1", FAKE_ENTRY_SLEEP="60")
        result, took, left = self.ended_at_the_limit(marker)
        self.assertEndedAtTheLimit(result, took)
        self.assertTrue(left, "a process outside the tree of the entry was ended")

    def test_a_refusal_to_end_the_entry_directly_after_its_tree_raises_nothing(self):
        # the system may refuse the direct call on a process which is ending with its tree already: the run still ends with code 7
        self.env["FAKE_ENTRY_SLEEP"] = "60"
        with mock.patch.object(subprocess.Popen, "kill", side_effect=OSError("the process is ending already")):
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
        self.assertEqual(error.code, 7)
        self.assertFalse(os.path.exists(self.record), "the entry went on after its limit")

    def test_where_the_entry_cannot_be_ended_the_tool_is_back_at_the_limit_and_says_so(self):
        # found by the review of the card: where the system refused the direct call on the entry and its tree did not end
        # it either, the tool waited for the entry without a limit and did not come back
        self.env["FAKE_ENTRY_SLEEP"] = "60"
        made, waits = [], []
        real_kill, real_wait = subprocess.Popen.kill, subprocess.Popen.wait

        def refused(self):
            raise OSError("refused")

        def waiting(self, timeout=None):
            waits.append(timeout)
            if timeout is None:
                time.sleep(60)  # the stand-in of the review: a wait without a limit is not given back
                return real_wait(self)
            raise subprocess.TimeoutExpired(self.args, timeout)

        not_ending = (mock.patch.object(headless.kernel32, "TerminateJobObject", lambda job, code: 1) if os.name == THE_SYSTEM
                      else mock.patch.object(headless.os, "killpg", lambda *arguments: None))
        with not_ending, mock.patch.object(subprocess, "Popen", noting(made)), mock.patch.object(subprocess.Popen, "kill", refused), \
                mock.patch.object(subprocess.Popen, "wait", waiting), mock.patch.object(headless, "GRACE", 2):
            began = time.time()
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
            took = time.time() - began
        for process in made:  # the entry is running still, since nothing could end it: it is ended here
            real_kill(process)
            real_wait(process)
        self.assertEqual(error.code, 9)
        self.assertEqual(str(error), NOT_ENDED[len("error: "):])
        self.assertTrue(waits and all(limit is not None and limit <= 2 for limit in waits), "the entry was waited for without a limit: %s" % waits)
        self.assertLess(took, 2, "the tool was not back at its limit: the readers of the output are not waited for where the entry was not ended")
        self.assertFalse(os.path.exists(self.record), "the entry was not running on, as the stand-in says")

    def test_the_output_of_the_entry_is_closed_after_the_limit(self):
        # found by the review of the card: the pipes of the entry were left open where the limit ended the run
        self.env["FAKE_ENTRY_SLEEP"] = "60"
        made = []
        with mock.patch.object(subprocess, "Popen", noting(made)):
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
        self.assertEqual(error.code, 7)
        (process,) = made
        self.assertTrue(process.stdout.closed and process.stderr.closed, "the output of the entry was left open")


@unittest.skipUnless(os.name == THE_SYSTEM, ONLY_A_JOB)
class Job(RunFixture, unittest.TestCase):
    """Where the system has jobs, the entry is put into one at its start."""

    @contextlib.contextmanager
    def noJob(self):
        """While the block runs, the system gives no job — the call which puts a process into one answers no — and what is made and let go is recorded."""
        with self.watched("CreateJobObjectW", "OpenProcess", "AssignProcessToJobObject", "TerminateJobObject", "CloseHandle") as calls:
            real, headless.kernel32.AssignProcessToJobObject = headless.kernel32.AssignProcessToJobObject, lambda job, process: 0
            try:
                yield calls
            finally:
                headless.kernel32.AssignProcessToJobObject = real

    def test_the_entry_is_put_into_a_job_at_its_start_and_every_handle_is_let_go_after_the_run(self):
        for outcome in ("in time", "at the limit"):
            with self.subTest(outcome=outcome):
                self.env.pop("FAKE_ENTRY_SLEEP", None)
                if outcome == "at the limit":
                    self.env["FAKE_ENTRY_SLEEP"] = "60"
                with self.watched("CreateJobObjectW", "OpenProcess", "AssignProcessToJobObject", "TerminateJobObject", "CloseHandle") as calls:
                    began = time.time()
                    result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
                    took = time.time() - began
                job, opened = calls[0][2], calls[1][2]
                self.assertEqual([name for name, _arguments, _result in calls],
                                 ["CreateJobObjectW", "OpenProcess", "AssignProcessToJobObject", "CloseHandle"] + (["TerminateJobObject"] if error else []) + ["CloseHandle"])
                self.assertEqual(calls[1][1][0], headless.PROCESS_TERMINATE | headless.PROCESS_SET_QUOTA)
                self.assertEqual(calls[2][1], (job, opened), "the entry was not put into the job which was made for it")
                self.assertEqual([call[1] for call in calls if call[0] == "CloseHandle"], [(opened,), (job,)], "a handle was not let go, or the job was let go first")
                if error:
                    self.assertEqual((error.code, calls[4][1]), (7, (job, 1)))
                    self.assertLess(took, DELAY - 1, "the tool was held past the limit, by a process the entry started")
                else:
                    self.assertIn("An answer of the stand-in", result["response"])

    def test_where_the_system_makes_no_job_or_opens_no_process_the_run_goes_on_and_nothing_is_kept(self):
        for refused in ("CreateJobObjectW", "OpenProcess"):
            with self.subTest(refused=refused):
                self.env["FAKE_ENTRY_SLEEP"] = "60"
                with self.watched("CreateJobObjectW", "OpenProcess", "CloseHandle") as calls:
                    setattr(headless.kernel32, refused, lambda *arguments: None)
                    _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
                self.assertEqual(error.code, 7)
                made = [call[2] for call in calls if call[0] == "CreateJobObjectW"]
                self.assertEqual([call[1] for call in calls if call[0] == "CloseHandle"], [(made[0],)] if made else [], "a job which was made was not let go")

    def test_where_the_system_gives_no_job_the_tree_is_followed_from_the_entry_and_the_message_says_so(self):
        marker = self.started(FAKE_ENTRY_CHILD_PIPES="inherit", FAKE_ENTRY_SLEEP="60")
        with self.noJob() as calls:
            began = time.time()
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
            took = time.time() - began
        self.assertEqual(error.code, 7)
        self.assertEqual(str(error), FOLLOWED[len("error: "):])
        self.assertLess(took, DELAY - 1, "the tool was held past the limit, by a process the entry started")
        time.sleep(max(0, began + DELAY + 1.5 - time.time()))
        self.assertFalse(os.path.exists(marker), "a process the entry started went on after the limit")
        self.assertEqual([name for name, _arguments, _result in calls], ["CreateJobObjectW", "OpenProcess", "CloseHandle", "CloseHandle"], "the job was not let go")

    def test_where_the_system_gives_no_job_a_process_whose_parent_has_ended_is_left(self):
        # the limit of following the tree from the entry, which the message names
        marker = self.started(FAKE_ENTRY_CHILD_PIPES="inherit", FAKE_ENTRY_CHILD_ORPHAN="1", FAKE_ENTRY_SLEEP="60")
        with self.noJob():
            began = time.time()
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
            took = time.time() - began
        self.assertEqual(error.code, 7)
        self.assertLess(took, DELAY - 1, "the tool was held by the output of the process which was left")
        time.sleep(max(0, began + DELAY + 1.5 - time.time()))
        self.assertTrue(os.path.exists(marker), "a process whose parent had ended was reached by following the tree from the entry")

    def test_where_the_tree_cannot_be_followed_the_entry_itself_is_still_ended(self):
        self.env["FAKE_ENTRY_SLEEP"] = "60"
        with self.noJob(), mock.patch.object(headless.subprocess, "run", side_effect=OSError("the program of the system is not there")):
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
        self.assertEqual(error.code, 7)
        self.assertFalse(os.path.exists(self.record), "the entry went on after its limit")


@unittest.skipUnless(os.name != THE_SYSTEM, ONLY_A_SESSION)
class Group(RunFixture, unittest.TestCase):
    """Where the system has sessions, the entry starts one of its own and its process group is ended."""

    def test_where_the_group_cannot_be_ended_the_entry_itself_is_still_ended(self):
        self.env["FAKE_ENTRY_SLEEP"] = "60"

        def refused(*arguments):
            raise PermissionError("a process in the group cannot be ended")
        with mock.patch.object(headless.os, "killpg", refused):
            _result, error = self.run_in_process("--prompt", "Take your time.", "--timeout", "1")
        self.assertEqual(error.code, 7)
        self.assertFalse(os.path.exists(self.record), "the entry went on after its limit")


class Identifier(RunFixture, unittest.TestCase):
    """The identifier of the session is read from the document the entry prints, and is looked at for what it is."""

    def test_an_identifier_that_is_not_text_is_named_and_nothing_is_verified_by_it(self):
        # found by the review of the published card: a number in place of the identifier stopped the tool
        long_list = ["sess_fake"] * 12
        for raw, named in (("42", "a number, 42"), ("4.5", "a number, 4.5"), ("null", "null"), ("[]", "a list, []"), ("true", "a boolean, true"), ("{}", "an object, {}"),
                           ('["sess_fake"]', 'a list, ["sess_fake"]'), (json.dumps(long_list), "a list, " + json.dumps(long_list)[:80])):
            with self.subTest(raw=raw):
                self.env["FAKE_ENTRY_SESSION_RAW"] = raw
                result = self.run_tool("--prompt", "Which session is this?")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn('Selection: account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the workspace)', result.stdout)
                self.assertIn("Session:   (not named by the entry as text: sessionId is %s)" % named, result.stdout)
                self.assertIn("Served by: %s; the model is not verified" % NOT_AS_TEXT, result.stdout)
                self.assertIn("Permission: asked plan; %s, so the mode is not verified. The shell and the writing tools are removed" % NOT_AS_TEXT, result.stdout)
                self.assertIn("An answer of the stand-in", result.stdout)
                document = json.loads(self.run_tool("--prompt", "Which session is this?", "--json").stdout)
                self.assertEqual((document["sessionId"], document["invalidSessionId"], document["served"]), (None, named, None))
                self.assertEqual(document["permission"], {"asked": "plan", "recorded": None})

    def test_with_a_log_of_the_day_an_identifier_that_is_not_text_stops_nothing(self):
        # the case of the review: a log of the day exists, also with the same number as the identifier of one of its records
        served = {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}
        log_line(42, "model.request.completed", served, self.logs)
        log_line("sess_fake", "model.request.completed", served, self.logs)
        for raw, named in (("42", "a number, 42"), ("null", "null"), ("[]", "a list, []")):
            with self.subTest(raw=raw):
                self.env["FAKE_ENTRY_SESSION_RAW"] = raw
                result = self.run_tool("--prompt", "Which model answers?")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("Session:   (not named by the entry as text: sessionId is %s)" % named, result.stdout)
                self.assertIn("Served by: %s; the model is not verified" % NOT_AS_TEXT, result.stdout)
                self.assertNotIn("account:other", result.stdout)

    def test_nothing_is_looked_up_by_an_identifier_that_is_not_text(self):
        self.store_selection(GLOBAL)
        log_line("sess_fake", "model.request.completed", {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}, self.logs)
        self.env["FAKE_ENTRY_SESSION_RAW"] = "42"
        looked = []
        for name in ("from_log", "stored_selection"):
            real = getattr(headless, name)

            def noting(*arguments, name=name, real=real):
                looked.append((name, arguments[1]))
                return real(*arguments)
            patcher = mock.patch.object(headless, name, noting)
            patcher.start()
            self.addCleanup(patcher.stop)
        for arguments in (("--prompt", "x"), ("--prompt", "x", "--continue"), ("--prompt", "x", "--resume", "sess_stored")):
            with self.subTest(arguments=arguments):
                _result, error = self.run_in_process(*arguments)
                self.assertIsNone(error, error)
        # the one lookup is made by the text the caller gave with --resume, before the entry runs
        self.assertEqual(looked, [("stored_selection", "sess_stored")])

    def test_a_continued_run_names_what_the_entry_printed_and_exposes_no_selection_by_it(self):
        self.env["FAKE_ENTRY_SESSION_RAW"] = "42"
        result = self.run_tool("--prompt", "Go on.", "--continue")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Selection: not exposed (the session is not named as text: sessionId is a number, 42); whether the session kept its selection is not known from the storage", result.stdout)
        self.assertIn('Current:   account:plan-of-the-test/model-a, options: {"reasoningLevel": "high"} (the workspace); the stored selection is not exposed, so a difference is not known', result.stdout)
        self.store_selection(GLOBAL)
        result = self.run_tool("--prompt", "Go on.", "--resume", "sess_stored")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Selection: account:plan-of-the-test/model-b, options: {"reasoningLevel": "max"} (stored in the session named with --resume; '
                      "the entry named the session as a number, 42)", result.stdout)
        document = json.loads(self.run_tool("--prompt", "Go on.", "--resume", "sess_stored", "--json").stdout)
        self.assertEqual((document["selection"], document["invalidSessionId"], document["served"]), (GLOBAL, "a number, 42", None))

    def test_nothing_printed_in_place_of_the_identifier_is_not_named_as_a_response(self):
        for raw in ("(absent)", '""'):
            with self.subTest(raw=raw):
                self.env["FAKE_ENTRY_SESSION_RAW"] = raw
                result = self.run_tool("--prompt", "Which session is this?")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Session:   (not named by the entry)", result.stdout)
                self.assertIn("Served by: not found in the log of the application; the model is not verified", result.stdout)
                document = json.loads(self.run_tool("--prompt", "Which session is this?", "--json").stdout)
                self.assertEqual((document["sessionId"], document["invalidSessionId"]), (None, None))

    def test_a_lone_surrogate_in_the_session_and_the_answer_is_replaced_without_a_traceback(self):
        self.env["FAKE_ENTRY_SESSION_RAW"] = r'"\ud800"'
        self.env["FAKE_ENTRY_ANSWER_RAW"] = r'"\udfff"'
        log_line("sess_fake", "model.request.completed", {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}, self.logs)
        result = self.run_tool("--prompt", "Which session is this?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn(r'sessionId is text with a lone surrogate, "\ud800"', result.stdout)
        self.assertIn("Served by: %s; the model is not verified" % NOT_AS_TEXT, result.stdout)
        self.assertTrue(result.stdout.rstrip().endswith("?"), result.stdout)
        document = json.loads(self.run_tool("--prompt", "Which session is this?", "--json").stdout)
        self.assertEqual(document["sessionId"], None)
        self.assertEqual(document["invalidSessionId"], r'text with a lone surrogate, "\ud800"')
        self.assertEqual(document["response"], "?")
        self.assertIsNone(document["served"])

    def test_a_lone_surrogate_in_resume_and_continue_does_not_stop_the_run(self):
        self.store_selection(GLOBAL)
        result, error = self.run_in_process("--prompt", "Go on.", "--resume", "\ud800")
        self.assertEqual(error.code, 4)
        self.assertIn("--resume must be usable UTF-8", str(error))
        self.assertFalse(os.path.exists(self.record), "the entry was started for an invalid --resume")
        self.env["FAKE_ENTRY_SESSION_RAW"] = r'"\ud800"'
        result, error = self.run_in_process("--prompt", "Go on.", "--continue")
        self.assertIsNone(error, error)
        self.assertEqual(result["invalidSessionId"], r'text with a lone surrogate, "\ud800"')
        self.assertIsNone(result["served"])

    def test_nul_in_prompt_and_resume_is_rejected_without_a_traceback(self):
        for arguments in (("--prompt", "a\x00b"), ("--prompt", "x", "--resume", "sess\x00fake")):
            result, error = self.run_in_process(*arguments)
            self.assertEqual(error.code, 4)
            self.assertIn("null byte", str(error))
            self.assertFalse(os.path.exists(self.record), "the entry was started for a null byte")

    def test_surrogate_file_and_log_dir_are_named_without_a_traceback(self):
        with self.assertRaises(headless.HeadlessError) as caught:
            headless.read_text("\ud800")
        self.assertEqual(caught.exception.code, 2)
        result, error = self.run_in_process("--prompt", "x", "--log-dir", "\ud800")
        self.assertIsNone(error, error)
        self.assertIsNone(result["served"])

    def test_a_lone_surrogate_in_the_report_is_replaced_in_json_and_text_modes(self):
        self.env["FAKE_ENTRY_ANSWER_RAW"] = r'"\udfff"'
        result = self.run_tool("--prompt", "Which encoding is this?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.rstrip().endswith("?"), result.stdout)
        document = json.loads(self.run_tool("--prompt", "Which encoding is this?", "--json").stdout)
        self.assertEqual(document["response"], "?")


class Storage(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="hw-headless-store-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.store = os.path.join(self.folder, "a space", "db.sqlite")
        session_store(self.store, [("sess_stored", "runtime/model_selection", 1, json.dumps({"modelSelection": PLAN})),
                                   ("sess_stored", "runtime/model_selection", 2, json.dumps({"modelSelection": GLOBAL})),
                                   ("sess_stored", "runtime/execution_state", 3, json.dumps({"mode": "build", "planEnabled": True})),
                                   ("sess_broken", "runtime/model_selection", 1, "{not json"),
                                   ("sess_shapeless", "runtime/model_selection", 1, json.dumps({"modelSelection": {"providerId": "account:plan-of-the-test"}}))])

    def test_the_latest_stored_selection_of_a_session_is_taken(self):
        self.assertEqual(headless.stored_selection(self.store, "sess_stored"), (GLOBAL, None))

    def test_a_stored_record_whose_json_is_not_an_object_is_named_and_raises_nothing(self):
        # found by the review of the card: the tool called a method of the parsed value before it looked at its kind
        objects_missing = [("null", "null"), ("empty_list", "[]"), ("list", "[1, 2]"), ("empty_text", '""'), ("text", '"text"'),
                           ("integer", "42"), ("fraction", "4.5"), ("true", "true"), ("false", "false")]
        # a column of text turns a number into text as it stores it, so a number reaches the tool as JSON and not as a value of another kind
        not_text = [("sql_null", None), ("bytes", b'{"modelSelection": null}')]
        add_entries(self.store, [("sess_" + label, "runtime/model_selection", 1, data) for label, data in objects_missing + not_text])
        for label, _data in objects_missing:
            self.assertEqual(headless.stored_selection(self.store, "sess_" + label), (None, "the record stored for this session is not an object"), label)
        for label, _data in not_text:
            self.assertEqual(headless.stored_selection(self.store, "sess_" + label), (None, "the selection stored for this session cannot be read"), label)

    def test_a_storage_that_holds_nothing_usable_is_named_and_nothing_is_assumed(self):
        self.assertEqual(headless.stored_selection(self.store, "sess_another"), (None, "the application holds no selection stored for this session"))
        self.assertEqual(headless.stored_selection(self.store, "sess_broken"), (None, "the selection stored for this session cannot be read"))
        self.assertEqual(headless.stored_selection(self.store, "sess_shapeless"), (None, "the selection stored for this session names no provider and model"))
        self.assertEqual(headless.stored_selection(os.path.join(self.folder, "absent.sqlite"), "sess_stored"), (None, "the session storage of the application is not found"))
        with open(os.path.join(self.folder, "text.sqlite"), "w", encoding="utf-8") as handle:
            handle.write("not a database")
        self.assertEqual(headless.stored_selection(os.path.join(self.folder, "text.sqlite"), "sess_stored"), (None, "the session storage of the application cannot be read"))

    def test_the_storage_is_opened_for_reading_alone_and_is_left_as_it_was(self):
        seen = []

        class Spy:
            Error = sqlite3.Error

            @staticmethod
            def connect(*arguments, **options):
                seen.append((arguments, options))
                return sqlite3.connect(*arguments, **options)

        before = sorted(os.listdir(os.path.dirname(self.store))), bytes_of(self.store)
        real, headless.sqlite3 = headless.sqlite3, Spy
        try:
            self.assertEqual(headless.stored_selection(self.store, "sess_stored"), (GLOBAL, None))
        finally:
            headless.sqlite3 = real
        (arguments, options), = seen
        self.assertTrue(options.get("uri"), "the storage was not opened by its URI")
        self.assertTrue(arguments[0].startswith("file:"), arguments[0])
        self.assertTrue(arguments[0].endswith("?mode=ro"), arguments[0])
        self.assertIn("%20", arguments[0], "a folder with a space was not escaped in the URI")
        after = sorted(os.listdir(os.path.dirname(self.store))), bytes_of(self.store)
        self.assertEqual(after, before, "the storage or its folder was changed by a read")

    def test_an_interpreter_without_the_module_names_that_and_goes_on(self):
        real, headless.sqlite3 = headless.sqlite3, None
        try:
            self.assertEqual(headless.stored_selection(self.store, "sess_stored"), (None, "this interpreter cannot read a database"))
        finally:
            headless.sqlite3 = real

    def test_a_lone_surrogate_in_a_storage_lookup_is_named_and_raises_nothing(self):
        self.assertEqual(headless.stored_selection(self.store, "\ud800"), (None, "the session storage of the application cannot be read"))


class Limits(RunFixture, unittest.TestCase):
    def test_a_slow_entry_is_ended_by_the_timeout_with_code_7(self):
        self.env["FAKE_ENTRY_SLEEP"] = "20"
        began = time.time()
        result = self.run_tool("--prompt", "Take your time.", "--timeout", "1", timeout=DELAY + 20)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertLess(time.time() - began, 10, "the entry was not ended at its limit")
        self.assertEqual(result.stderr.strip(), ENDED)
        self.assertEqual(result.stdout, "")
        time.sleep(0.5)
        self.assertFalse(os.path.exists(self.record), "the entry went on after its limit")

    def test_a_message_about_a_wrong_argument_outside_ascii_is_written_in_utf8_into_a_pipe_and_into_a_file(self):
        # found by the review of the published card: the message of the parser came before the streams were set to UTF-8,
        # so under an interpreter started isolated, where the locale is not UTF-8, it came out in the encoding of the locale
        for value in ("ошибка", "≤", "5秒"):
            with self.subTest(value=value):
                command = [sys.executable, "-I", TOOL, "run", "entry", "--cwd", ".", "--prompt", "x", "--timeout", value]
                done = subprocess.run(command, capture_output=True, env=self.env, timeout=60)
                self.assertEqual(done.returncode, 4, done.stderr)
                self.assertIn(("invalid int value: '%s'" % value).encode("utf-8"), done.stderr)
                into = os.path.join(self.folder, "err.txt")
                with open(into, "wb") as handle:
                    done = subprocess.run(command, stdout=handle, stderr=handle, env=self.env, timeout=60)
                self.assertEqual(done.returncode, 4)
                self.assertIn(value.encode("utf-8"), bytes_of(into))

    def test_a_timeout_that_is_not_a_number_of_seconds_over_zero_is_refused_before_the_entry_starts(self):
        messages = {}
        for value in ("0", "-5", "abc", "1.5"):
            result = self.run_tool("--prompt", "Take your time.", "--timeout", value)
            self.assertEqual(result.returncode, 4, value)
            self.assertFalse(os.path.exists(self.record), "the entry was started for --timeout %s" % value)
            messages[value] = result.stderr
        self.assertIn("error: --timeout is 0: name a number of seconds greater than zero", messages["0"])
        self.assertIn("error: --timeout is -5: name a number of seconds greater than zero", messages["-5"])
        self.assertIn("invalid int value", messages["abc"])
        self.assertIn("invalid int value", messages["1.5"])
        write(self.settings, "{not json")
        result = self.run_tool("--prompt", "x", "--timeout", "0")  # the argument is refused before the settings are read
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertNotIn("does not hold JSON", result.stderr)

    def test_the_streams_use_utf8_and_replacement_before_the_arguments_are_read(self):
        write(self.settings, json.dumps(self.chosen))
        code = ("import sys; sys.path.insert(0, %r); import headless; "
                "print(headless.main(['select', '--cwd', %r, '--settings', %r])); "
                "print(sys.stdout.errors); print(sys.stderr.errors)" % (os.path.dirname(TOOL), self.cwd, self.settings))
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-3:], ["0", "replace", "replace"], done.stdout)

    def test_the_timeout_at_the_clock_boundary_is_accepted_and_a_greater_one_is_refused_before_the_entry_starts(self):
        result = self.run_tool("--prompt", "Take your time.", "--timeout", "2147483")
        self.assertEqual(result.returncode, 0, result.stderr)
        os.remove(self.record)
        for value in ("2147484", "100000000000000000000"):
            result = self.run_tool("--prompt", "Take your time.", "--timeout", value, raw="{not json")
            self.assertEqual(result.returncode, 4, value)
            self.assertIn("name no more than 2147483 seconds", result.stderr)
            self.assertNotIn("OverflowError", result.stderr)
            self.assertNotIn("does not hold JSON", result.stderr)
            self.assertFalse(os.path.exists(self.record), "the entry was started for --timeout %s" % value)

    def test_an_outer_limit_longer_than_the_timeout_gets_the_code_of_the_tool(self):
        self.env["FAKE_ENTRY_SLEEP"] = "20"
        result = self.run_tool("--prompt", "Take your time.", "--timeout", "1", timeout=30)
        self.assertEqual(result.returncode, 7, result.stderr)

    def test_an_outer_limit_that_ends_the_tool_first_leaves_the_entry_running(self):
        # the launcher ends the tool alone: no report and no code of the tool come out, and the entry runs on to its end
        self.env["FAKE_ENTRY_SLEEP"] = "4"
        write(self.settings, json.dumps(self.chosen))
        command = [sys.executable, "-I", TOOL, "run", self.entry, "--runtime", sys.executable, "--cwd", self.cwd, "--prompt", "Take your time.",
                   "--settings", self.settings, "--provider-config", self.config, "--log-dir", self.logs, "--session-db", self.store, "--timeout", "60"]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        with self.assertRaises(subprocess.TimeoutExpired):
            process.communicate(timeout=1.5)
        process.kill()
        out, err = process.communicate(timeout=10)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual((out, err), (b"", b""), "a report or a message came out of a tool the launcher had ended")
        self.assertFalse(os.path.exists(self.record), "the entry ended with the tool")
        deadline = time.time() + 20
        while not os.path.exists(self.record) and time.time() < deadline:
            time.sleep(0.2)
        self.assertTrue(os.path.exists(self.record), "the entry did not run on to its end after the tool was ended")


if __name__ == "__main__":
    unittest.main()
