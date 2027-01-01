"""Checks of the headless handoff: the selection a new session gets, and a run through a fake entry.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "headless.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import headless  # noqa: E402  — the tool itself, for its way of opening the session storage

PLAN = {"providerId": "account:plan-of-the-test", "modelId": "model-a", "options": {"reasoningLevel": "high"}}
GLOBAL = {"providerId": "account:plan-of-the-test", "modelId": "model-b", "options": {"reasoningLevel": "max"}}
START_EVENT = "bootstrap.app.startup.runtime_config.completed"

# A stand-in for the bundled entry: it answers with the document the entry prints, writes what it was given to a record
# and, when asked, a line of the log of the application; the test tells it what to do through the environment.
# It may sleep first, and then it writes the record: a run that ends it early leaves no record.
# It is run by the interpreter of the test itself, through --runtime.
FAKE_ENTRY = '''
import json, os, sys, time

args = sys.argv[1:]
if os.environ.get("FAKE_ENTRY_FAIL"):
    sys.stderr.write("noise of the entry" + chr(10) + "Error: " + os.environ["FAKE_ENTRY_FAIL"] + " (traceId: 0)" + chr(10))
    sys.exit(1)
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
sys.stdout.write(json.dumps({"sessionId": session, "response": os.environ.get("FAKE_ENTRY_ANSWER", "An answer of the stand-in"), "usage": {}, "projection": {}}) + chr(10))
sys.stderr.write("Built-in bundle skipped (not due)" + chr(10))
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


def call(*args, env=None, timeout=None):
    command = [sys.executable, "-I", TOOL] + list(args)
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
    """A folder for the run, a fake entry, a log folder, a session storage and the environment of a plain shell."""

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
        write(self.entry, FAKE_ENTRY)
        # the environment of a plain shell: a session of the application that runs the test adds its own variables
        self.env = {name: value for name, value in os.environ.items() if not name.upper().startswith("ZCODE_")}
        self.env.update({"FAKE_ENTRY_RECORD": self.record, "FAKE_ENTRY_LOG_DIR": self.logs,
                         "ZCODE_SESSION_ID": "sess_of_the_calling_session", "ZCODE_DATA_BASE_DIR": self.folder, "ZCODE_OFFICIAL_ENDPOINT_TOKEN": "a-value-of-the-test"})
        for name in ("FAKE_ENTRY_FAIL", "FAKE_ENTRY_SERVE", "FAKE_ENTRY_MODE", "FAKE_ENTRY_SLEEP", "FAKE_ENTRY_SESSION", "FAKE_ENTRY_ANSWER"):
            self.env.pop(name, None)
        self.chosen = {"currentModelSelection": GLOBAL, "currentModelSelectionByWorkspace": {self.cwd: PLAN}}

    def run_tool(self, *arguments, settings=None, timeout=None, raw=None):
        write(self.settings, raw if raw is not None else json.dumps(self.chosen if settings is None else settings))
        return call("run", self.entry, "--runtime", sys.executable, "--cwd", self.cwd, "--settings", self.settings,
                    "--provider-config", self.config, "--log-dir", self.logs, "--session-db", self.store, *arguments, env=self.env, timeout=timeout)

    def recorded(self):
        return json.loads(text_of(self.record))

    def store_selection(self, selection, session="sess_stored", created=1):
        session_store(self.store, [(session, "runtime/model_selection", created, json.dumps({"modelSelection": selection}))])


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


class Limits(RunFixture, unittest.TestCase):
    def test_a_slow_entry_is_ended_by_the_timeout_with_code_7(self):
        self.env["FAKE_ENTRY_SLEEP"] = "20"
        began = time.time()
        result = self.run_tool("--prompt", "Take your time.", "--timeout", "1")
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertLess(time.time() - began, 10, "the entry was not ended at its limit")
        self.assertIn("error: the entry did not end in 1 seconds and was ended. The session it started stays in the storage of the application with its turn not completed, "
                      "where the application lists it; name more seconds with --timeout for a longer prompt.", result.stderr)
        self.assertEqual(result.stdout, "")
        time.sleep(0.5)
        self.assertFalse(os.path.exists(self.record), "the entry went on after its limit")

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
