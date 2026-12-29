"""Checks of the brief of a handoff against the synthetic fixtures.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "fixtures")
WORKSPACE = os.path.join(FIXTURES, "workspace")
TOOL = os.path.join(ROOT, "tools", "handoff.py")
RUSSIAN_HEADER = "| Дата | Сессия | Проект / компонент | Состояние | Результат или точка остановки | Следующий шаг | Журнал / источник |"


def run(*args, workspace=WORKSPACE, cwd=None):
    command = [sys.executable, "-I", TOOL]
    command += ["--workspace", workspace] if workspace else []
    return subprocess.run(command + list(args), capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def copy_fixtures(case, name="hw-handoff-"):
    """Give a test a temporary copy of the fixtures that it may change."""
    folder = tempfile.mkdtemp(prefix=name)
    case.addCleanup(shutil.rmtree, folder, True)
    shutil.copytree(FIXTURES, folder, dirs_exist_ok=True)
    return folder


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def russian_registry(folder):
    """Turn the registry of the copy into one with Russian column names."""
    path = os.path.join(folder, "workspace", "sessions", "INDEX.md")
    lines = read(path).splitlines()
    lines = [RUSSIAN_HEADER if line.startswith("| Date |") else line for line in lines]
    write(path, "\n".join(lines) + "\n")
    return os.path.join(folder, "workspace")


class Brief(unittest.TestCase):
    def test_a_review_brief_names_the_sender_the_reader_the_limits_and_the_report(self):
        result = run("--goal", "Review the staged change", "--project", "atlas", "--review")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("This is an automated handoff from a session that works in the workspace", result.stdout)
        self.assertIn("your part is the review", result.stdout)
        self.assertIn("Review the staged change", result.stdout)
        self.assertIn("--workspace %s --project atlas" % WORKSPACE.replace(os.sep, "/"), result.stdout)
        self.assertIn("Nothing but your own journal and your own row of the session registry.", result.stdout)
        self.assertIn("a commit or a publication, the deletion of a file, a folder or a session", result.stdout)
        self.assertIn("`workspace-session`", result.stdout)
        self.assertIn("Defects, each with its file, its line and a way to reproduce it", result.stdout)
        self.assertNotIn("The result; the checks you ran", result.stdout)
        self.assertTrue(result.stdout.endswith("\n"))

    def test_a_work_brief_lists_what_may_be_changed(self):
        result = run("--goal", "Fix the importer", "--project", "atlas", "--may", "projects/atlas/src", "--may", "tests")
        self.assertEqual(result.returncode, 0, result.stderr)
        space = WORKSPACE.replace(os.sep, "/")
        self.assertIn("Only what is listed, and your own journal and your own row of the session registry:", result.stdout)
        self.assertIn("- `%s/projects/atlas/src`" % space, result.stdout)
        self.assertIn("- `%s/tests`" % space, result.stdout)
        self.assertNotIn("Nothing but your own journal", result.stdout)
        self.assertIn("The result; the checks you ran with their outcomes; the limits and the open questions; the next concrete step.", result.stdout)
        self.assertNotIn("your part is the review", result.stdout)

    def test_the_brief_says_when_a_project_states_the_roles_of_its_sides(self):
        self.assertNotIn("states the roles of its sides", run("--goal", "Work", "--project", "atlas").stdout)
        folder = copy_fixtures(self)
        write(os.path.join(folder, "projects", "atlas", "ROLES.md"), "# Roles\n\n## makes — SOME_VARIABLE\n\n- role: all the work\n")
        self.assertIn("The project states the roles of its sides in a roles file; the reader names your side", run("--goal", "Work", "--project", "atlas", workspace=os.path.join(folder, "workspace")).stdout)

    def test_an_unknown_project_is_refused_also_after_a_project_with_roles(self):
        folder = copy_fixtures(self)
        write(os.path.join(folder, "projects", "atlas", "ROLES.md"), "# Roles\n\n## makes — SOME_VARIABLE\n\n- role: all the work\n")
        result = run("--goal", "Work", "--project", "atlas,castor", workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, 4)
        self.assertEqual(result.stdout, "")
        self.assertIn("unknown project 'castor'", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(folder, "brief.md")))
        refused = run("--goal", "Work", "--project", "atlas,castor", "--out", os.path.join(folder, "brief.md"), workspace=os.path.join(folder, "workspace"))
        self.assertEqual(refused.returncode, 4)
        self.assertFalse(os.path.exists(os.path.join(folder, "brief.md")), "nothing is written for a refused brief")

    def test_the_whole_workspace_is_read_when_no_project_is_named(self):
        result = run("--goal", "Sort what waits")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Run the status reader for the whole workspace; it names the active tasks and the open sessions:", result.stdout)
        self.assertNotIn(" --project", result.stdout)

    def test_a_russian_registry_gets_a_russian_brief(self):
        space = russian_registry(copy_fixtures(self))
        result = run("--goal", "Проверить изменение", "--project", "atlas", "--review", workspace=space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Это автоматическая передача работы", result.stdout)
        self.assertIn("## Что просят\n\nПроверить изменение", result.stdout)
        self.assertIn("## Что вернуть\n\nДефекты — с файлом, строкой", result.stdout)
        self.assertNotIn("## What is asked", result.stdout)

    def test_an_unknown_project_an_empty_goal_and_an_empty_path_are_refused(self):
        unknown = run("--goal", "Work", "--project", "castor")
        self.assertEqual(unknown.returncode, 4)
        self.assertEqual(unknown.stdout, "")
        self.assertIn("unknown project 'castor'; registered: atlas, borealis, harbor", unknown.stderr)
        self.assertEqual(run("--goal", "  ").returncode, 4)
        self.assertEqual(run("--goal", "Work", "--may", "").returncode, 4)
        self.assertEqual(run("--goal", "Work", "--project", "../elsewhere").returncode, 4)

    def test_the_nearest_workspace_is_taken_and_the_brief_can_be_written_to_a_file(self):
        folder = copy_fixtures(self)
        self.assertEqual(run("--goal", "Work", workspace=None, cwd=WORKSPACE).returncode, 0)
        target = os.path.join(folder, "brief.md")
        result = run("--goal", "Work", "--out", target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("This is an automated handoff", read(target))
        self.assertEqual(run("--goal", "Work", workspace=os.path.join(folder, "projects")).returncode, 3)

    def test_a_path_with_a_space_is_quoted_on_the_command_line(self):
        folder = copy_fixtures(self)
        roomy = os.path.join(folder, "a room")
        os.mkdir(roomy)
        shutil.move(os.path.join(folder, "workspace"), os.path.join(roomy, "workspace"))
        result = run("--goal", "Work", workspace=os.path.join(roomy, "workspace"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--workspace "%s"' % os.path.join(roomy, "workspace").replace(os.sep, "/"), result.stdout)


if __name__ == "__main__":
    unittest.main()
