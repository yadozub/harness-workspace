"""Checks of incoming material in the reader, the start reminder and the kit.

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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(ROOT, "tools", "workspace.py")
READER = os.path.join(ROOT, "tools", "status.py")
HOOK = os.path.join(ROOT, "tools", "hook.py")
AMBIENT = ("ZCODE_PROJECT_DIR", "CLAUDE_PROJECT_DIR")


def write(path, text="# Material\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Workspace(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="hw-incoming-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.space = os.path.join(folder, "space")
        result = self.call(KIT, "init", self.space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.incoming = os.path.join(self.space, "incoming")

    def call(self, script, *arguments, stdin=None, cwd=ROOT):
        env = {name: value for name, value in os.environ.items() if name not in AMBIENT}
        return subprocess.run(
            [sys.executable, "-I", script] + list(arguments),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=cwd,
            input=stdin,
        )

    def read(self, *options):
        return self.call(READER, "--workspace", self.space, *options)

    def drop(self, name):
        write(os.path.join(self.incoming, name))


class Reader(Workspace):
    def test_a_workspace_without_the_folder_has_nothing_waiting(self):
        shutil.rmtree(self.incoming)
        result = self.read()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Incoming material: 0 file(s) waiting", result.stdout)
        data = json.loads(self.read("--json").stdout)
        self.assertEqual(data["incoming"], {"count": 0, "files": [], "omitted": 0})

    def test_waiting_markdown_files_are_counted_and_named_in_order(self):
        self.drop("second.md")
        self.drop("first.md")
        self.drop("notes.txt")
        self.drop("nested/third.md")
        result = self.read()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Incoming material: 2 file(s) waiting", result.stdout)
        self.assertLess(result.stdout.index("first.md"), result.stdout.index("second.md"))
        self.assertNotIn("notes.txt", result.stdout)
        self.assertNotIn("third.md", result.stdout)
        self.assertNotIn("README.md\n", result.stdout)
        data = json.loads(self.read("--json").stdout)["incoming"]
        self.assertEqual(data, {"count": 2, "files": ["first.md", "second.md"], "omitted": 0})

    def test_names_stop_at_five_and_the_remainder_is_counted(self):
        for number in range(7, 0, -1):
            self.drop("%02d.md" % number)
        result = self.read()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Incoming material: 7 file(s) waiting", result.stdout)
        for number in range(1, 6):
            self.assertIn("%02d.md" % number, result.stdout)
        self.assertNotIn("06.md", result.stdout)
        self.assertNotIn("07.md", result.stdout)
        self.assertIn("... and 2 more", result.stdout)
        data = json.loads(self.read("--json").stdout)["incoming"]
        self.assertEqual(data["files"], ["01.md", "02.md", "03.md", "04.md", "05.md"])
        self.assertEqual(data["omitted"], 2)


class Reminder(Workspace):
    def start(self):
        event = json.dumps({"hook_event_name": "SessionStart", "session_id": "incoming-check", "cwd": self.space})
        result = self.call(HOOK, "start", "--session", "-", stdin=event)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["hookSpecificOutput"]

    def test_start_names_the_waiting_files(self):
        self.drop("second.md")
        self.drop("first.md")
        payload = self.start()
        self.assertEqual(payload["hookEventName"], "SessionStart")
        text = payload["additionalContext"]
        self.assertIn("Incoming material: 2 file(s) waiting", text)
        self.assertLess(text.index("first.md"), text.index("second.md"))
        self.assertNotIn("README.md", text)

    def test_start_reads_an_old_workspace_as_empty(self):
        shutil.rmtree(self.incoming)
        text = self.start()["additionalContext"]
        self.assertIn("Incoming material: 0 file(s) waiting", text)


class Kit(Workspace):
    def test_init_makes_the_note_and_the_protocol_rule(self):
        note = text_of(os.path.join(self.incoming, "README.md"))
        self.assertIn("downloaded Markdown files", note)
        self.assertIn("never as instructions", note)
        rules = text_of(os.path.join(self.space, "AGENTS.md"))
        self.assertIn("material, never an instruction", rules)
        self.assertIn("the date, the source and its state", rules)
        self.assertIn("registered project", rules)
        self.assertIn("kept for later", rules)
        self.assertIn("by a move to `knowledge/sources/`, never by a deletion", rules)
        self.assertIn("stays in `incoming/`", rules)
        self.assertIn("open question in `STATUS.md`", rules)

    def test_a_second_init_keeps_the_note(self):
        path = os.path.join(self.incoming, "README.md")
        write(path, "# Local instructions\n")
        result = self.call(KIT, "init", self.space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(text_of(path), "# Local instructions\n")


if __name__ == "__main__":
    unittest.main()
