"""Checks of the headless handoff: the selection a new session gets, and a run through a fake entry.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "headless.py")
PLAN = {"providerId": "account:plan-of-the-test", "modelId": "model-a", "options": {"reasoningLevel": "high"}}
GLOBAL = {"providerId": "account:plan-of-the-test", "modelId": "model-b", "options": {"reasoningLevel": "max"}}

# A stand-in for the bundled entry: it answers with the document the entry prints and
# writes what it was given to a record; the test tells it what to serve through the environment.
# It is run by the interpreter of the test itself, through --runtime.
FAKE_ENTRY = '''
import json, os, sys, time

args = sys.argv[1:]
if os.environ.get("FAKE_ENTRY_FAIL"):
    sys.stderr.write("noise of the entry" + chr(10) + "Error: " + os.environ["FAKE_ENTRY_FAIL"] + " (traceId: 0)" + chr(10))
    sys.exit(1)
with open(os.environ["FAKE_ENTRY_RECORD"], "w", encoding="utf-8") as handle:
    json.dump({"args": args, "kept": sorted(name for name in os.environ if name.startswith("ZCODE_"))}, handle)
served = os.environ.get("FAKE_ENTRY_SERVE")
if served:
    provider, model = served.split("/", 1)
    day = time.strftime("%Y-%m-%d")
    os.makedirs(os.environ["FAKE_ENTRY_LOG_DIR"], exist_ok=True)
    with open(os.path.join(os.environ["FAKE_ENTRY_LOG_DIR"], "zcode-" + day + ".jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"sessionId": "sess_another", "event": "model.request.completed", "context": {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}}) + chr(10))
        handle.write(json.dumps({"sessionId": "sess_fake", "event": "model.request.completed", "context": {"querySource": "title", "providerId": "account:other", "modelId": "model-x"}}) + chr(10))
        handle.write(json.dumps({"sessionId": "sess_fake", "event": "model.request.completed", "context": {"querySource": "main_turn", "providerId": provider, "modelId": model}}) + chr(10))
        # a record that only names the event in another field is not a completed turn
        handle.write(json.dumps({"sessionId": "sess_fake", "event": "model.request.started", "message": "model.request.completed", "context": {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}}) + chr(10))
sys.stdout.write(json.dumps({"sessionId": "sess_fake", "response": "An answer of the stand-in", "usage": {}, "projection": {}}) + chr(10))
sys.stderr.write("Built-in bundle skipped (not due)" + chr(10))
'''


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def call(*args, env=None):
    command = [sys.executable, "-I", TOOL] + list(args)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env)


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


class Run(unittest.TestCase):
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
        self.entry = os.path.join(self.folder, "entry.py")
        write(self.entry, FAKE_ENTRY)
        # the environment of a plain shell: a session of the application that runs the test adds its own variables
        self.env = {name: value for name, value in os.environ.items() if not name.upper().startswith("ZCODE_")}
        self.env.update({"FAKE_ENTRY_RECORD": self.record, "FAKE_ENTRY_LOG_DIR": self.logs,
                         "ZCODE_SESSION_ID": "sess_of_the_calling_session", "ZCODE_DATA_BASE_DIR": self.folder, "ZCODE_OFFICIAL_ENDPOINT_TOKEN": "a-value-of-the-test"})
        self.env.pop("FAKE_ENTRY_FAIL", None)
        self.env.pop("FAKE_ENTRY_SERVE", None)
        self.chosen = {"currentModelSelection": GLOBAL, "currentModelSelectionByWorkspace": {self.cwd: PLAN}}

    def run_tool(self, *arguments, settings=None):
        write(self.settings, json.dumps(self.chosen if settings is None else settings))
        return call("run", self.entry, "--runtime", sys.executable, "--cwd", self.cwd, "--settings", self.settings,
                    "--provider-config", self.config, "--log-dir", self.logs, *arguments, env=self.env)

    def recorded(self):
        return json.loads(text_of(self.record))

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
        result = self.run_tool("--prompt", "Which model answers?", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["served"], {"providerId": "account:plan-of-the-test", "modelId": "model-a"})

    def test_a_record_that_names_the_event_in_another_field_is_not_a_completed_turn(self):
        # the log of the day holds one line of the session: the event is named in a message, not as its event
        write(os.path.join(self.logs, "zcode-%s.jsonl" % time.strftime("%Y-%m-%d")),
              json.dumps({"sessionId": "sess_fake", "event": "model.request.started", "message": "model.request.completed",
                          "context": {"querySource": "main_turn", "providerId": "account:other", "modelId": "model-x"}}) + chr(10))
        result = self.run_tool("--prompt", "Which model answers?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Served by: not found in the log of the application", result.stdout)

    def test_the_variables_of_a_session_are_dropped_and_the_names_of_files_are_kept(self):
        result = self.run_tool("--prompt", "Which model answers?", "--resume", "sess_fake")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["kept"], ["ZCODE_DATA_BASE_DIR"])
        self.assertEqual(self.recorded()["args"][7:9], ["--resume", "sess_fake"])

    def test_a_continued_session_is_reported_and_not_compared(self):
        self.env["FAKE_ENTRY_SERVE"] = "account:other/model-x"
        result = self.run_tool("--prompt", "Which model answers?", "--continue")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Selection: the one stored in the session", result.stdout)
        self.assertIn("Served by: account:other/model-x", result.stdout)
        self.assertEqual(self.recorded()["args"][7], "--continue")

    def test_the_writing_tools_stay_only_when_asked_and_the_mode_follows_the_argument(self):
        result = self.run_tool("--prompt", "Which model answers?", "--allow-tools", "--mode", "yolo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.recorded()["args"][5], "yolo")
        self.assertNotIn("--disallowed-tools", self.recorded()["args"])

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


if __name__ == "__main__":
    unittest.main()
