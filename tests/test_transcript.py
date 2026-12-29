"""Checks of the readable view of an export against a synthetic protocol log.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "transcript.py")
LOG = os.path.join(ROOT, "fixtures", "wire", "main.jsonl")
HELPER = os.path.join(ROOT, "fixtures", "wire", "helper.jsonl")


def run(*args):
    return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True, encoding="utf-8")


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def clock(milliseconds):
    return datetime.fromtimestamp(milliseconds / 1000, timezone.utc).strftime("%H:%M:%S") + " UTC"


def result_of(log, call):
    """The output the synthetic log holds for a tool call, read from the log itself."""
    for line in text_of(log).splitlines():
        record = json.loads(line)
        if record.get("event", {}).get("toolCallId") == call and record["event"]["type"] == "tool.result":
            return record["event"]["result"]["output"]


def archive(case, *entries, logs=True):
    """An export made in a temporary folder from the synthetic logs and whatever else is given."""
    folder = tempfile.mkdtemp(prefix="hw-transcript-")
    case.addCleanup(shutil.rmtree, folder, True)
    path = os.path.join(folder, "export.zip")
    with zipfile.ZipFile(path, "w") as handle:
        if logs:
            handle.writestr("agents/helper/wire.jsonl", text_of(HELPER))
            handle.writestr("agents/main/wire.jsonl", text_of(LOG))
        for name, content in entries:
            handle.writestr(name, content)
    return path


def one_log(case, *records):
    """A protocol log of the given records in a temporary folder."""
    folder = tempfile.mkdtemp(prefix="hw-transcript-")
    case.addCleanup(shutil.rmtree, folder, True)
    path = os.path.join(folder, "wire.jsonl")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n")
    return path


class View(unittest.TestCase):
    def test_a_log_shows_its_turns_and_names_what_was_left_out(self):
        result = run(LOG)
        self.assertEqual(result.returncode, 0, result.stderr)
        for expected in (
            "# View of a session export\n",
            "- Protocol: 1.5\n",
            "- Logs: main, 37 records and 2 turns\n",
            "- Left out: context.append_message 2, environment.set_binding 1, metadata 1, permission.set_mode 1, profile.bind 1,",
            "- Not known: a.record.never.seen 1\n",
            "### Turn 1 — %s\n" % clock(1790000000010),
            "### Turn 2 — %s\n" % clock(1790000001000),
            "> Print the names of the files of this folder.\n",
            '[Injected: session_start_hook, 107 characters; starts: <hook_result hook_event="SessionStart">]\n',
            "> *thinking, 12 ms:* A listing is needed first.\n",
            "**Shell** — `ls` (in /space)\n",
            "```\nAGENTS.md\nSTATUS.md\n```\n\n_result, 5 ms_\n",
            "Two files: the rules and the state.\n",
            "_The turn ended: completed, 20 ms._\n",
            '**Read** — `{"file_path": "/space/AGENTS.md"}`\n',
            "_error, 3 ms_\n",
            "_The turn ended: completed, 55 ms._\n",
        ):
            self.assertIn(expected, result.stdout)
        self.assertNotIn("You are an agent of the fixture.", result.stdout, "the profile is left out")
        self.assertTrue(result.stdout.endswith("_The turn ended: completed, 55 ms._\n"))

    def test_a_long_result_and_a_thinking_part_are_cut_unless_full(self):
        whole = result_of(LOG, "t-2")
        shown = run(LOG, "--max", "50").stdout
        self.assertIn(whole[:50].rstrip() + "\n```\n\n_result, 4 ms; %d more characters_\n" % (len(whole) - len(whole[:50].rstrip())), shown)
        self.assertNotIn(whole, shown)
        self.assertIn("1 block was cut", shown)
        full = run(LOG, "--full").stdout
        self.assertIn(whole, full)
        self.assertNotIn("more characters", full)
        self.assertNotIn("are cut to", full)
        self.assertIn("> *thinking, 12 ms:* A listing … 17 more characters\n", run(LOG, "--max", "10").stdout)
        tiny = run(LOG, "--max", "10").stdout
        self.assertIn("Two files: the rules and the state.\n", tiny, "the text of the agent is never cut")
        self.assertIn("The rules are short; the count command is not available on this machine.\n", tiny)
        self.assertIn("> Read the rules and count their lines.\n", tiny, "nor is a prompt")

    def test_an_archive_gives_every_log_and_nothing_else_of_it(self):
        path = archive(self, ("manifest.json", json.dumps({"title": "MARKER-MANIFEST"})), ("logs/global/diagnostic.log", "MARKER-GLOBAL-LOG\n"))
        result = run(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- Logs: main, 37 records and 2 turns, helper, 4 records and 1 turn\n", result.stdout)
        self.assertLess(result.stdout.index("## main\n"), result.stdout.index("## helper\n"))
        self.assertIn("> Count the files.\n", result.stdout)
        self.assertIn("2 files.\n", result.stdout)
        for marker in ("MARKER-MANIFEST", "MARKER-GLOBAL-LOG"):
            self.assertNotIn(marker, result.stdout)

    def test_an_archive_without_a_log_and_a_missing_file_are_refused(self):
        empty = run(archive(self, ("manifest.json", "{}"), logs=False))
        self.assertEqual(empty.returncode, 3)
        self.assertIn("no protocol log under agents/", empty.stderr)
        self.assertEqual(empty.stdout, "")
        missing = run(os.path.join(tempfile.gettempdir(), "no-such-export.zip"))
        self.assertEqual(missing.returncode, 3)
        self.assertIn("neither an archive nor a file", missing.stderr)

    def test_a_line_that_cannot_be_read_is_counted_and_the_view_goes_on(self):
        with open(LOG, encoding="utf-8") as handle:
            text = handle.read()
        folder = tempfile.mkdtemp(prefix="hw-transcript-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "wire.jsonl")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text + "{not json\n" + json.dumps({"type": "a.new.kind", "agentId": "main"}) + "\n[1, 2]\n")
        result = run(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("- Lines that could not be read: 2\n", result.stdout)
        self.assertIn("- Not known: a.new.kind 1, a.record.never.seen 1\n", result.stdout)
        self.assertIn("_The turn ended: completed, 55 ms._\n", result.stdout)

    def test_the_view_is_written_to_a_file_and_max_is_checked(self):
        folder = tempfile.mkdtemp(prefix="hw-transcript-")
        self.addCleanup(shutil.rmtree, folder, True)
        target = os.path.join(folder, "view.md")
        result = run(LOG, "--out", target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(text_of(target).startswith("# View of a session export\n"))
        self.assertEqual(run(LOG, "--max", "0").returncode, 4)
        self.assertEqual(run(LOG, "--max", "many").returncode, 4)

    def test_backticks_in_a_command_and_in_a_result_get_their_own_fence(self):
        prompt = {"type": "turn.prompt", "input": [{"type": "text", "text": "Run it."}], "turnId": 0, "time": 1790000000000}
        call = {"type": "context.append_loop_event", "event": {"type": "tool.call", "toolCallId": "x", "name": "Shell", "args": {"command": "echo `date`"}, "display": {"kind": "command", "command": "echo `date`"}}}
        result = {"type": "context.append_loop_event", "event": {"type": "tool.result", "toolCallId": "x", "result": {"output": "```\ncode\n```\n", "isError": False}}}
        view = run(one_log(self, prompt, call, result)).stdout
        self.assertIn("- Protocol: not stated\n", view)
        self.assertIn("- Logs: main, 3 records and 1 turn\n", view)
        self.assertIn("**Shell** —\n```\necho `date`\n```\n", view)
        self.assertIn("````\n```\ncode\n```\n````\n", view)
        self.assertIn("_The turn has no end in this log._\n", view)

    def test_a_record_with_a_unicode_line_separator_stays_whole(self):
        # a log is written as UTF-8, and the separators of a line other than the line feed are legal inside a JSON string
        prompt = {"type": "turn.prompt", "input": [{"type": "text", "text": "before" + chr(0x2028) + "after"}], "turnId": 0, "time": 1790000000000}
        call = {"type": "context.append_loop_event", "event": {"type": "tool.call", "toolCallId": "x", "name": "Shell", "args": {"command": "echo"}, "display": {"kind": "command", "command": "echo"}}}
        result = {"type": "context.append_loop_event", "event": {"type": "tool.result", "toolCallId": "x", "result": {"output": "one" + chr(0x85) + "two" + chr(0x2029) + "three", "isError": False}}}
        ended = {"type": "turn.ended", "turnId": 0, "reason": "completed", "durationMs": 7}
        view = run(one_log(self, prompt, call, result, ended)).stdout
        self.assertIn("- Logs: main, 4 records and 1 turn\n", view)
        self.assertNotIn("could not be read", view)
        self.assertIn("before" + chr(0x2028) + "after\n", view)
        self.assertIn("one" + chr(0x85) + "two" + chr(0x2029) + "three\n", view)
        self.assertIn("_The turn ended: completed, 7 ms._\n", view)


if __name__ == "__main__":
    unittest.main()
