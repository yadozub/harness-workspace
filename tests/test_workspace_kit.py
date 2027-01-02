"""Checks of the self-contained workspace skill package and of its ZIP."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import package_workspace_kit as kit  # noqa: E402


def call(script, *arguments):
    return subprocess.run([sys.executable, "-I", script] + list(arguments), capture_output=True, text=True, encoding="utf-8")


def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class WorkspaceKit(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="hw-workspace-kit-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.output = os.path.join(self.folder, "package")
        self.archive = os.path.join(self.folder, "workspace-kit.zip")

    def test_the_package_is_complete_and_has_no_external_or_sensitive_material(self):
        result = kit.build(self.output, self.archive)
        self.assertTrue(os.path.isfile(os.path.join(self.output, "SKILL.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.output, "LICENSE")))
        self.assertLess(result["bytes"], 50 * 1024 * 1024)
        with zipfile.ZipFile(self.archive) as package:
            names = set(package.namelist())
            for name in names:
                if name.endswith((".md", ".py", ".txt")):
                    text = package.read(name).decode("utf-8")
                    self.assertNotIn("http://", text, name)
                    self.assertNotIn("https://", text, name)
        self.assertIn("SKILL.md", names)
        self.assertIn("tools/workspace.py", names)
        self.assertIn("tools/status.py", names)
        self.assertIn("tools/session.py", names)
        self.assertIn("templates/AGENTS.md", names)
        self.assertIn("skills/status-reader/SKILL.md", names)
        self.assertIn("skills/workspace-session/SKILL.md", names)
        for name in names:
            self.assertFalse(name.startswith(("/", "../")), name)
            self.assertNotIn("..", name.split("/"))
            self.assertNotIn("__pycache__", name)
            self.assertNotIn(".git", name.split("/"))
            self.assertNotIn("secrets", name.split("/"))
            self.assertNotIn("credentials", name.split("/"))
            self.assertNotIn("NEXT_STEP.md", name)
            self.assertNotIn("TASKS.md", name)
            self.assertNotIn("decisions.md", name)
        with open(os.path.join(self.output, "SKILL.md",), encoding="utf-8") as handle:
            skill = handle.read()
        self.assertTrue(skill.startswith("---\nname: harness-workspace\ndescription: "))
        self.assertNotIn("http://", skill)
        self.assertNotIn("https://", skill)
        self.assertNotIn("D" + ":\\", skill)
        self.assertNotIn("D" + ":/", skill)

    def test_repeated_builds_are_byte_for_byte_identical(self):
        first = kit.build(self.output, self.archive)
        second_output = os.path.join(self.folder, "another-package")
        second_archive = os.path.join(self.folder, "another-workspace-kit.zip")
        second = kit.build(second_output, second_archive)
        self.assertEqual((first["files"], first["bytes"], first["sha256"]), (second["files"], second["bytes"], second["sha256"]))
        self.assertEqual(sha256(self.archive), sha256(second_archive))

    def test_a_nonempty_output_is_rejected(self):
        os.makedirs(self.output)
        with open(os.path.join(self.output, "keep.txt"), "w", encoding="utf-8") as handle:
            handle.write("keep")
        with self.assertRaisesRegex(RuntimeError, "absent or empty"):
            kit.build(self.output, self.archive)
        with open(os.path.join(self.output, "keep.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep")

    def test_the_package_creates_a_workspace_and_runs_a_session(self):
        kit.build(self.output, self.archive)
        workspace = os.path.join(self.folder, "workspace")
        done = call(os.path.join(self.output, "tools", "workspace.py"), "init", workspace)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = call(os.path.join(self.output, "tools", "status.py"), "--workspace", workspace, "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        done = call(os.path.join(self.output, "tools", "session.py"), "--workspace", workspace, "start", "--name", "check-package", "--goal", "Check the package")
        self.assertEqual(done.returncode, 0, done.stderr)
        done = call(os.path.join(self.output, "tools", "session.py"), "--workspace", workspace, "close", "--name", "check-package", "--result", "works", "--next", "none")
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(os.path.join(workspace, "sessions", "INDEX.md"), encoding="utf-8") as handle:
            self.assertIn("check-package", handle.read())
        brief = os.path.join(self.folder, "brief.md")
        done = call(os.path.join(self.output, "tools", "handoff.py"), "--workspace", workspace, "--goal", "Check the handoff", "--out", brief)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(brief, encoding="utf-8") as handle:
            self.assertIn("Check the handoff", handle.read())

    def test_the_zip_is_usable_from_a_clean_extraction(self):
        kit.build(self.output, self.archive)
        extracted = os.path.join(self.folder, "extracted")
        with zipfile.ZipFile(self.archive) as package:
            package.extractall(extracted)
        workspace = os.path.join(self.folder, "workspace-from-zip")
        done = call(os.path.join(extracted, "tools", "workspace.py"), "init", workspace)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = call(os.path.join(extracted, "tools", "session.py"), "--workspace", workspace, "start", "--name", "zip-check", "--goal", "Check the zip")
        self.assertEqual(done.returncode, 0, done.stderr)
        done = call(os.path.join(extracted, "tools", "session.py"), "--workspace", workspace, "close", "--name", "zip-check", "--result", "works", "--next", "none")
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
