"""Checks of the self-contained workspace skill package and of its ZIP."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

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

    def source_copy(self):
        root = os.path.join(self.folder, "source")
        for relative in kit.files():
            target = os.path.join(root, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, relative), target)
        return root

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
                    self.assertIsNone(re.search(r"[A-Za-z]:[\\/]|/ho" + r"me/|/Use" + r"rs/", text), name)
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

    def test_secret_cache_and_binary_files_never_reach_the_package(self):
        source = self.source_copy()
        planted = (
            os.path.join("skills", ".env"),
            os.path.join("skills", "private.key"),
            os.path.join("templates", "credentials", "token.pem"),
            os.path.join("templates", "__pycache__", "cache.pyc"),
            os.path.join("skills", "debug.log"),
            os.path.join("templates", "binary.bin"),
        )
        for relative in planted:
            target = os.path.join(source, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as handle:
                handle.write(b"do not package")
        with mock.patch.object(kit, "ROOT", source):
            kit.build(self.output, self.archive)
        with zipfile.ZipFile(self.archive) as package:
            names = set(package.namelist())
        for relative in planted:
            self.assertNotIn(relative, names)

    def test_repeated_builds_replace_the_package_and_a_missing_source_preserves_it(self):
        first = kit.build(self.output, self.archive)
        stale = os.path.join(self.output, "stale.txt")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("stale")
        second = kit.build(self.output, self.archive)
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertFalse(os.path.exists(stale))
        source = self.source_copy()
        os.remove(os.path.join(source, "tools", "hook.py"))
        before = sha256(self.archive)
        with mock.patch.object(kit, "ROOT", source), self.assertRaisesRegex(RuntimeError, "missing package source"):
            kit.build(self.output, self.archive)
        self.assertEqual(sha256(self.archive), before)
        self.assertEqual([name for name in os.listdir(self.folder) if name.startswith(".workspace-kit-")], [])

    def test_crlf_sources_produce_the_same_zip(self):
        first = kit.build(self.output, self.archive)
        source = self.source_copy()
        for relative in kit.files():
            path = os.path.join(source, relative)
            if relative.endswith((".md", ".py")):
                with open(path, "rb") as handle:
                    data = handle.read()
                with open(path, "wb") as handle:
                    handle.write(data.replace(b"\n", b"\r\n"))
        with mock.patch.object(kit, "ROOT", source):
            second = kit.build(os.path.join(self.folder, "crlf-package"), self.archive)
        self.assertEqual(first["sha256"], second["sha256"])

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
        project = os.path.join(self.folder, "project")
        os.makedirs(project)
        done = call(os.path.join(extracted, "tools", "workspace.py"), "add-project", "demo", "--directory", project, "--workspace", workspace, "--init-status")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.isfile(os.path.join(workspace, "projects", "demo.md")))


if __name__ == "__main__":
    unittest.main()
