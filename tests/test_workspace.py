"""Checks of the kit: a workspace made from the repository, and projects registered in it.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(ROOT, "tools", "workspace.py")
READER = os.path.join(ROOT, "tools", "status.py")
SKELETON = (
    "AGENTS.md",
    "STATUS.md",
    "sessions/INDEX.md",
    "sessions/TEMPLATE.md",
    "knowledge/INDEX.md",
    "projects/INDEX.md",
    "projects/TEMPLATE.md",
    "decisions/README.md",
)
SKILL = os.path.join(".agents", "skills", "status-reader", "SKILL.md")
ROW = "| `%s` | %s | `%s` | [Card](%s.md) | `AGENTS.md` | STATUS.md |"
RUSSIAN_CARD = """# <Название проекта>

- ID: `<короткий-стабильный-id>`
- Локальный каталог: `<абсолютный путь>`
- Локальный статусный документ: `<абсолютный путь>`
- Тип: <сервис / сайт / другое>
- Дата регистрации: YYYY-MM-DD
- Дата проверки ссылок: YYYY-MM-DD

## Назначение

<Краткое описание проекта.>
"""


def call(script, *arguments):
    command = [sys.executable, "-I", script] + list(arguments)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8")


def kit(*arguments):
    return call(KIT, *arguments)


def reader(workspace, project=None, *options):
    arguments = ["--workspace", workspace] + (["--project", project] if project else []) + list(options)
    return call(READER, *arguments)


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def bytes_of(path):
    with open(path, "rb") as handle:
        return handle.read()


def write(path, text, newline="\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as handle:
        handle.write(text)


def slashes(path):
    return path.replace(os.sep, "/")


def project(folder, name="site", rules=True, status="STATUS.md"):
    """Make the folder of a project with a status document and, unless said otherwise, rules."""
    path = os.path.join(folder, name)
    write(os.path.join(path, status), "# %s\n\n## Active tasks\n\n- Nothing is active.\n" % name)
    if rules:
        write(os.path.join(path, "AGENTS.md"), "# Rules\n")
    return path


def snapshot(folder):
    """The bytes of every file under a folder, by relative path."""
    files = {}
    for base, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            files[os.path.relpath(path, folder)] = bytes_of(path)
    return files


def scratch(case):
    """A temporary folder that is removed after the test."""
    folder = tempfile.mkdtemp(prefix="hw-kit-")
    case.addCleanup(shutil.rmtree, folder, True)
    return folder


def made_workspace(case, folder=None):
    """A workspace made by the kit; the folder is temporary unless one is given."""
    folder = folder or scratch(case)
    space = os.path.join(folder, "space")
    result = kit("init", space)
    case.assertEqual(result.returncode, 0, result.stderr)
    return space


class Init(unittest.TestCase):
    def test_the_skeleton_and_the_skill_are_made_and_the_reader_reads_the_workspace(self):
        space = made_workspace(self)
        for relative in SKELETON + (SKILL,):
            self.assertTrue(os.path.isfile(os.path.join(space, *relative.split("/"))), relative)
        result = reader(space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 1", result.stdout)
        self.assertIn("Open sessions: 0", result.stdout)

    def test_the_skill_names_the_reader_and_the_workspace(self):
        space = made_workspace(self)
        skill = text_of(os.path.join(space, *SKILL.split("/")))
        self.assertNotIn("READER_PATH", skill)
        self.assertNotIn("WORKSPACE_PATH", skill)
        self.assertIn(slashes(READER), skill)
        self.assertIn(slashes(space), skill)

    def test_the_date_of_the_status_is_filled_in_and_no_placeholder_is_left(self):
        space = made_workspace(self)
        status = text_of(os.path.join(space, "STATUS.md"))
        self.assertIn(time.strftime("%Y-%m-%d"), status)
        for relative in SKELETON:
            self.assertNotIn("<YYYY-MM-DD>", text_of(os.path.join(space, *relative.split("/"))), relative)

    def test_a_second_run_changes_nothing(self):
        space = made_workspace(self)
        before = snapshot(space)
        again = kit("init", space)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(snapshot(space), before)
        self.assertIn("Created: 0", again.stdout)
        self.assertIn("Kept, a file was already there: %d" % len(before), again.stdout)

    def test_a_file_that_is_there_already_is_kept(self):
        space = os.path.join(scratch(self), "space")
        write(os.path.join(space, "AGENTS.md"), "# Rules of this workspace\n")
        result = kit("init", space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(text_of(os.path.join(space, "AGENTS.md")), "# Rules of this workspace\n")
        self.assertTrue(os.path.isfile(os.path.join(space, "STATUS.md")))

    def test_like_copies_the_rules_the_templates_and_the_decisions(self):
        folder = scratch(self)
        old = os.path.join(folder, "old")
        write(os.path.join(old, "AGENTS.md"), "# Rules of the old workspace\n")
        write(os.path.join(old, "sessions", "TEMPLATE.md"), "# Old journal\n")
        write(os.path.join(old, "projects", "TEMPLATE.md"), "# Old card\n")
        write(os.path.join(old, "decisions", "0001-first.md"), "# First decision\n")
        write(os.path.join(old, "STATUS.md"), "# Old state\n")
        write(os.path.join(old, "sessions", "INDEX.md"), "# Old registry\n")
        space = os.path.join(folder, "new")
        result = kit("init", space, "--like", old)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(text_of(os.path.join(space, "AGENTS.md")), "# Rules of the old workspace\n")
        self.assertEqual(text_of(os.path.join(space, "sessions", "TEMPLATE.md")), "# Old journal\n")
        self.assertEqual(text_of(os.path.join(space, "projects", "TEMPLATE.md")), "# Old card\n")
        self.assertEqual(text_of(os.path.join(space, "decisions", "0001-first.md")), "# First decision\n")
        self.assertNotEqual(text_of(os.path.join(space, "STATUS.md")), "# Old state\n")
        self.assertNotEqual(text_of(os.path.join(space, "sessions", "INDEX.md")), "# Old registry\n")
        self.assertEqual(reader(space).returncode, 0)

    def test_like_needs_a_workspace(self):
        folder = scratch(self)
        empty = os.path.join(folder, "empty")
        os.mkdir(empty)
        space = os.path.join(folder, "space")
        result = kit("init", space, "--like", empty)
        self.assertEqual(result.returncode, 3)
        self.assertFalse(os.path.exists(space), "nothing is made from a folder that is not a workspace")


class AddProject(unittest.TestCase):
    def setUp(self):
        self.folder = scratch(self)
        self.space = made_workspace(self, self.folder)
        self.registry = os.path.join(self.space, "projects", "INDEX.md")

    def add(self, identifier, directory, *options):
        return kit("add-project", identifier, "--directory", directory, "--workspace", self.space, *options)

    def rows(self):
        return [line for line in text_of(self.registry).splitlines() if line.startswith("| `")]

    def test_a_project_inside_the_workspace_is_registered_by_a_relative_path(self):
        site = project(self.space)
        result = self.add("site", site, "--type", "site")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rows(), ["| `site` | site | `site` | [Card](site.md) | `AGENTS.md` | STATUS.md |"])
        card = text_of(os.path.join(self.space, "projects", "site.md"))
        today = time.strftime("%Y-%m-%d")
        for line in (
            "- ID: `site`",
            "- Local directory: `site`",
            "- Local status document: STATUS.md",
            "- Type: site",
            "- Registered: %s" % today,
            "- Links checked: %s" % today,
        ):
            self.assertIn(line, card)
        self.assertIn("<A short description of the project.>", card, "the prose of the card is left to be written")
        shown = reader(self.space, "site")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("Project:  site (site)", shown.stdout)
        self.assertIn("Directory: %s" % slashes(site), shown.stdout)
        self.assertIn("Entry:    %s" % slashes(os.path.join(site, "AGENTS.md")), shown.stdout)
        self.assertIn("## Active tasks", shown.stdout)

    def test_a_project_outside_the_workspace_is_registered_by_its_absolute_path(self):
        site = project(self.folder, "elsewhere")
        result = self.add("elsewhere", site, "--name", "Elsewhere")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rows(), ["| `elsewhere` | Elsewhere | `%s` | [Card](elsewhere.md) | `AGENTS.md` | STATUS.md |" % slashes(site)])
        self.assertEqual(reader(self.space, "elsewhere").returncode, 0)

    def test_without_rules_the_project_has_no_entry_point(self):
        site = project(self.space, "bare", rules=False)
        result = self.add("bare", site)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| not designated |", self.rows()[0])
        self.assertIn("Entry:    not designated", reader(self.space, "bare").stdout)

    def test_next_step_serves_as_the_status_document_when_there_is_no_other(self):
        site = project(self.space, "steps", status="NEXT_STEP.md")
        self.assertEqual(self.add("steps", site).returncode, 0)
        self.assertIn("| NEXT_STEP.md |", self.rows()[0])
        self.assertIn("Status:   %s" % slashes(os.path.join(site, "NEXT_STEP.md")), reader(self.space, "steps").stdout)

    def test_a_named_status_document_is_taken_over_one_that_is_found(self):
        site = project(self.space, "named", status="NEXT_STEP.md")
        write(os.path.join(site, "CURRENT.md"), "# Current\n")
        result = self.add("named", site, "--status", "CURRENT.md")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| CURRENT.md |", self.rows()[0])

    def test_without_a_status_document_nothing_is_registered(self):
        site = os.path.join(self.space, "bare-site")
        write(os.path.join(site, "AGENTS.md"), "# Rules\n")
        before = snapshot(self.space)
        result = self.add("bare-site", site)
        self.assertEqual(result.returncode, 5)
        self.assertIn("--init-status", result.stderr)
        self.assertEqual(snapshot(self.space), before)

    def test_a_stub_status_document_is_written_only_when_asked_for(self):
        site = os.path.join(self.space, "site")
        write(os.path.join(site, "AGENTS.md"), "# Rules\n")
        result = self.add("site", site, "--name", "The Site", "--init-status")
        self.assertEqual(result.returncode, 0, result.stderr)
        stub = text_of(os.path.join(site, "STATUS.md"))
        self.assertIn("# The Site", stub)
        self.assertIn(time.strftime("%Y-%m-%d"), stub)
        self.assertIn("(a stub was written)", result.stdout)
        self.assertEqual(reader(self.space, "site").returncode, 0)

    def test_an_existing_status_document_is_not_replaced_by_a_stub(self):
        site = project(self.space, "kept")
        before = bytes_of(os.path.join(site, "STATUS.md"))
        result = self.add("kept", site, "--init-status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(bytes_of(os.path.join(site, "STATUS.md")), before)
        self.assertNotIn("a stub was written", result.stdout)

    def test_the_id_must_be_short_and_stable(self):
        site = project(self.space)
        for identifier in ("Site", "my/site", "site ", "my.site"):
            with self.subTest(identifier=identifier):
                self.assertEqual(self.add(identifier, site).returncode, 4)
        self.assertEqual(self.rows(), [])

    def test_a_project_is_registered_once(self):
        site = project(self.space)
        self.assertEqual(self.add("site", site).returncode, 0)
        again = self.add("site", site)
        self.assertEqual(again.returncode, 4)
        self.assertIn("registered already", again.stderr)
        self.assertEqual(len(self.rows()), 1)

    def test_the_directory_of_the_project_must_exist(self):
        result = self.add("ghost", os.path.join(self.folder, "missing"))
        self.assertEqual(result.returncode, 4)
        self.assertIn("does not exist", result.stderr)
        self.assertEqual(self.rows(), [])

    def test_a_missing_entry_point_or_status_document_is_an_error(self):
        site = project(self.space)
        self.assertEqual(self.add("site", site, "--entry", "RULES.md").returncode, 4)
        self.assertEqual(self.add("site", site, "--status", "CURRENT.md").returncode, 4)
        self.assertEqual(self.rows(), [])

    def test_the_folder_must_be_a_workspace(self):
        site = project(self.folder)
        result = kit("add-project", "site", "--directory", site, "--workspace", self.folder)
        self.assertEqual(result.returncode, 3)
        self.assertIn("init", result.stderr)

    def test_the_card_follows_the_template_of_the_workspace_in_its_own_language(self):
        write(os.path.join(self.space, "projects", "TEMPLATE.md"), RUSSIAN_CARD)
        site = project(self.space)
        result = self.add("site", site, "--type", "сайт")
        self.assertEqual(result.returncode, 0, result.stderr)
        card = text_of(os.path.join(self.space, "projects", "site.md"))
        today = time.strftime("%Y-%m-%d")
        for line in (
            "- ID: `site`",
            "- Локальный каталог: `site`",
            "- Локальный статусный документ: STATUS.md",
            "- Тип: сайт",
            "- Дата регистрации: %s" % today,
            "- Дата проверки ссылок: %s" % today,
        ):
            self.assertIn(line, card)
        self.assertIn("<Краткое описание проекта.>", card)
        self.assertEqual(reader(self.space, "site").returncode, 0)

    def test_the_row_goes_after_the_last_row_of_the_first_table(self):
        for name in ("first", "second", "third"):
            self.assertEqual(self.add(name, project(self.space, name)).returncode, 0, name)
        lines = text_of(self.registry).splitlines()
        self.assertEqual(self.rows(), [ROW % (name, name, name, name) for name in ("first", "second", "third")])
        table, section = lines.index(ROW % ("first", "first", "first", "first")), lines.index("## Rules of the registry")
        self.assertLess(table, section, "the section that follows the table stays after it")
        self.assertEqual(lines[section + 2], "- Before working on a project, read its card, then its local rules and the pointer to its next step.")

    def test_a_registry_without_a_table_leaves_no_card(self):
        write(self.registry, "# Project registry\n\nNo table here.\n")
        result = self.add("site", project(self.space))
        self.assertEqual(result.returncode, 3)
        self.assertFalse(os.path.exists(os.path.join(self.space, "projects", "site.md")))

    def test_the_line_ends_of_the_registry_are_kept(self):
        write(self.registry, text_of(self.registry), newline="\r\n")
        result = self.add("site", project(self.space))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"\n", bytes_of(self.registry).replace(b"\r\n", b""), "every line still ends with CRLF")
        self.assertEqual(len(self.rows()), 1)

    def test_a_name_that_would_break_the_registry_is_refused(self):
        site = project(self.space)
        before = snapshot(self.space)
        for name in ("Two | parts", "back`tick", "two\nlines"):
            with self.subTest(name=name):
                result = self.add("site", site, "--name", name)
                self.assertEqual(result.returncode, 4)
                self.assertIn("may not contain a table bar", result.stderr)
        self.assertEqual(snapshot(self.space), before, "a refused name changes nothing")

    def test_a_file_name_that_would_break_the_registry_is_refused(self):
        site = project(self.space)
        result = self.add("site", site, "--status", "a|b.md", "--init-status")
        self.assertEqual(result.returncode, 4)
        self.assertEqual(self.rows(), [])
        self.assertFalse(os.path.exists(os.path.join(site, "a|b.md")))

    def test_a_folder_cannot_be_made_the_status_document(self):
        site = os.path.join(self.space, "site")
        write(os.path.join(site, "AGENTS.md"), "# Rules\n")
        before = snapshot(self.space)
        result = self.add("site", site, "--status", ".", "--init-status")
        self.assertEqual(result.returncode, 4)
        self.assertIn("is a folder", result.stderr)
        self.assertEqual(self.rows(), [])
        self.assertEqual(snapshot(self.space), before)

    def test_a_stub_that_cannot_be_written_leaves_nothing_registered(self):
        site = os.path.join(self.space, "site")
        write(os.path.join(site, "AGENTS.md"), "# Rules\n")
        write(os.path.join(site, "sub"), "a file where a folder would be needed\n")
        before = snapshot(self.space)
        result = self.add("site", site, "--status", "sub/STATUS.md", "--init-status")
        self.assertEqual(result.returncode, 6)
        self.assertEqual(self.rows(), [], "the registry has no row")
        self.assertFalse(os.path.exists(os.path.join(self.space, "projects", "site.md")), "the card is taken back")
        self.assertEqual(snapshot(self.space), before)
        os.remove(os.path.join(site, "sub"))
        fixed = self.add("site", site, "--status", "sub/STATUS.md", "--init-status")
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertEqual(reader(self.space, "site").returncode, 0, "a second run starts clean")


if __name__ == "__main__":
    unittest.main()
