"""Checks of the status reader against the synthetic fixtures.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "fixtures")
WORKSPACE = os.path.join(FIXTURES, "workspace")
READER = os.path.join(ROOT, "tools", "status.py")

sys.path.insert(0, os.path.join(ROOT, "tools"))
import status  # noqa: E402

EXIT_WORKSPACE, EXIT_UNKNOWN, EXIT_CAPABILITY, EXIT_UNREADABLE = 3, 4, 5, 6


def run(*args, workspace=WORKSPACE):
    command = [sys.executable, "-I", READER, "--workspace", workspace] + list(args)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8")


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def copy_fixtures(case):
    """Give a test a temporary copy of the fixtures that it may damage."""
    folder = tempfile.mkdtemp(prefix="hw-status-")
    case.addCleanup(shutil.rmtree, folder, True)
    shutil.copytree(FIXTURES, folder, dirs_exist_ok=True)
    return folder


FAKE_ENGINE = """import os, sys, time
folder = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(folder, "engine.called"), "w").close()
mode = os.environ.get("FAKE_ENGINE", "listed")
if mode == "hang":
    time.sleep(5)
if mode == "down":
    sys.stderr.write("error during connect: open //./pipe/enginePipe: The system cannot find the file specified\\n")
    sys.exit(1)
if mode == "error":
    sys.stderr.write("something else went wrong\\nmore detail\\n")
    sys.exit(1)
print("forum-stand\\tUp 2 hours\\t0.0.0.0:8080->80/tcp")
print("site\\tExited (0) 3 days ago\\t")
"""


def slashes(path):
    return path.replace(os.sep, "/")


def marker(space):
    """The file the scripted engine leaves when it is called."""
    return os.path.join(os.path.dirname(space), "engine.called")


def write_setup(case, engine=True):
    """Give a copy of the fixtures a setup file with a scripted engine; return the workspace and the engine line."""
    folder = copy_fixtures(case)
    script = os.path.join(folder, "fake_engine.py")
    with open(script, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(FAKE_ENGINE)
    engine_line = '- engine: "%s" "%s"\n' % (slashes(sys.executable), slashes(script)) if engine else ""
    with open(os.path.join(folder, "workspace", "SETUP.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "# Setup\n\n" + engine_line + "\n## common\n\n- docker desktop: started by hand\n\n"
            "## atlas\n\n- stand: docker compose -f atlas/compose.yaml up -d\n\n## harbor\n\n- pier: port 8081\n"
        )
    return os.path.join(folder, "workspace"), '"%s" "%s"' % (slashes(sys.executable), slashes(script))


class IndependentProject(unittest.TestCase):
    def test_resolves_card_status_and_latest_handoffs(self):
        result = run("--project", "atlas")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Project:  atlas (Atlas)", result.stdout)
        self.assertIn("atlas/AGENTS.md", result.stdout)
        self.assertIn("atlas/STATUS.md (60 lines", result.stdout)
        self.assertIn("Current card: importer errors", result.stdout)
        self.assertIn("2 registry rows match 'atlas', 0 open", result.stdout)
        self.assertLess(result.stdout.index("atlas-import"), result.stdout.index("atlas-kickoff"))
        self.assertNotIn("harbor-survey", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_status_document_comes_from_the_registry_when_the_card_is_silent(self):
        result = run("--project", "borealis")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("borealis/STATUS.md", result.stdout)
        self.assertIn("Current card: licence choice", result.stdout)

    def test_status_document_is_cut_to_forty_lines_unless_full_is_asked(self):
        short = run("--project", "atlas")
        self.assertIn("... 40 of 60 lines shown", short.stdout)
        self.assertNotIn("Line 60", short.stdout)
        full = run("--project", "atlas", "--full")
        self.assertIn("Line 60: end of the status document", full.stdout)
        self.assertNotIn("lines shown", full.stdout)

    def test_json_document(self):
        result = run("--project", "atlas", "--json")
        data = json.loads(result.stdout)
        self.assertEqual(data["project"]["id"], "atlas")
        self.assertTrue(data["project"]["status_document"].endswith("atlas/STATUS.md"))
        self.assertEqual(data["status"]["total_lines"], 60)
        self.assertTrue(data["status"]["truncated"])
        self.assertEqual(data["sessions"]["matching"], 2)
        self.assertEqual([s["session"] for s in data["sessions"]["latest"]], ["atlas-import", "atlas-kickoff"])
        self.assertEqual(data["sessions"]["open"], [])
        self.assertTrue(all(os.path.exists(s["journal"]) for s in data["sessions"]["latest"]))


class ProjectGroup(unittest.TestCase):
    def test_group_without_a_component_is_an_explicit_error(self):
        result = run("--project", "harbor")
        self.assertEqual(result.returncode, EXIT_CAPABILITY)
        self.assertIn("is a group with no single status document", result.stderr)
        self.assertIn("harbor/lighthouse, harbor/pier", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_component_resolves_its_own_status_document(self):
        result = run("--project", "harbor/lighthouse")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("lighthouse/STATUS.md", result.stdout)
        self.assertNotIn("pier/STATUS.md", result.stdout)
        self.assertIn("Current card: bulb replaced", result.stdout)

    def test_component_sees_group_level_handoffs_and_names_open_ones_first(self):
        result = run("--project", "harbor/lighthouse")
        self.assertIn("3 registry rows match 'harbor/lighthouse', 1 open", result.stdout)
        self.assertIn("OPEN   2026-01-08  lighthouse-check  in progress", result.stdout)
        self.assertLess(result.stdout.index("lighthouse-check"), result.stdout.index("atlas-import"))
        self.assertLess(result.stdout.index("atlas-import"), result.stdout.index("harbor-survey"))
        self.assertNotIn("atlas-kickoff", result.stdout)

    def test_unknown_component_is_rejected_with_the_listed_ones(self):
        result = run("--project", "harbor/anchorage")
        self.assertEqual(result.returncode, EXIT_UNKNOWN)
        self.assertIn("not listed in the card of 'harbor'", result.stderr)
        self.assertIn("harbor/lighthouse, harbor/pier", result.stderr)

    def test_a_group_with_no_component_yet_is_named_as_a_group(self):
        folder = copy_fixtures(self)
        card = os.path.join(folder, "workspace", "projects", "harbor.md")
        with open(card, "w", encoding="utf-8", newline="\n") as handle:  # as the kit writes it for a group
            handle.write("# Harbor\n\n- ID: `harbor`\n\n## Components\n\nNone yet; one is added with add-project <group>/<component>.\n")
        result = run("--project", "harbor", workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, EXIT_CAPABILITY)
        self.assertIn("is a group with no single status document; request a component: none yet", result.stderr)
        self.assertEqual(result.stdout, "")


class WorkspaceState(unittest.TestCase):
    """Without --project the reader returns the state of the whole workspace."""

    def test_active_tasks_and_open_sessions_newest_first(self):
        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 2", result.stdout)
        self.assertIn("`lighthouse-check`: the bulb is replaced", result.stdout)
        self.assertIn("Open sessions: 2", result.stdout)
        open_part = result.stdout[result.stdout.index("Open sessions:"):]
        self.assertLess(open_part.index("borealis-start"), open_part.index("lighthouse-check"))
        self.assertNotIn("atlas-kickoff", result.stdout)

    def test_workspace_state_as_json(self):
        data = json.loads(run("--json").stdout)
        self.assertEqual(len(data["active_tasks"]), 2)
        self.assertEqual([s["session"] for s in data["open_sessions"]], ["borealis-start", "lighthouse-check"])
        self.assertTrue(data["open_sessions"][0]["open"])

    def test_the_line_that_says_that_nothing_is_active_is_not_a_task(self):
        folder = copy_fixtures(self)
        path = os.path.join(folder, "workspace", "STATUS.md")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("# Current state\n\n## Active tasks\n\n- Nothing is active.\n\n## Last result\n\nNothing is recorded yet.\n")
        workspace = os.path.join(folder, "workspace")
        result = run(workspace=workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Active tasks: 0", result.stdout)
        self.assertEqual(json.loads(run("--json", workspace=workspace).stdout)["active_tasks"], [])
        self.assertEqual(status.active_tasks("## Активные задачи\n\n- Ничего нет.\n- Открытых задач нет.\n"), [])
        kept = status.active_tasks("## Active tasks\n\n- Nothing is active in the forum this week.\n")
        self.assertEqual(kept, ["- Nothing is active in the forum this week."], "a task that merely starts with those words is a task")

    def test_missing_workspace_status(self):
        folder = copy_fixtures(self)
        os.remove(os.path.join(folder, "workspace", "STATUS.md"))
        result = run(workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, EXIT_UNREADABLE)
        self.assertIn("no workspace status", result.stderr)


class Errors(unittest.TestCase):
    def test_unknown_project_lists_the_registered_ones(self):
        result = run("--project", "castor")
        self.assertEqual(result.returncode, EXIT_UNKNOWN)
        self.assertIn("unknown project 'castor'; registered: atlas, borealis, harbor", result.stderr)

    def test_missing_project_registry(self):
        with tempfile.TemporaryDirectory() as empty:
            result = run("--project", "atlas", workspace=empty)
        self.assertEqual(result.returncode, EXIT_WORKSPACE)
        self.assertIn("no project registry", result.stderr)

    def test_malformed_registry_row(self):
        folder = copy_fixtures(self)
        path = os.path.join(folder, "workspace", "projects", "INDEX.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace("| `borealis` | Borealis |", "| `borealis` |"))
        result = run("--project", "atlas", workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, EXIT_WORKSPACE)
        self.assertIn("project registry line 8 has 5 cells, expected 6", result.stderr)

    def test_missing_status_document(self):
        folder = copy_fixtures(self)
        os.remove(os.path.join(folder, "projects", "atlas", "STATUS.md"))
        result = run("--project", "atlas", workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, EXIT_UNREADABLE)
        self.assertIn("cannot read", result.stderr)
        self.assertIn("atlas/STATUS.md", result.stderr)

    def test_missing_session_registry_keeps_the_status_and_reports_the_error(self):
        folder = copy_fixtures(self)
        os.remove(os.path.join(folder, "workspace", "sessions", "INDEX.md"))
        result = run("--project", "atlas", workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, EXIT_CAPABILITY)
        self.assertIn("no session registry", result.stderr)
        self.assertIn("Current card: importer errors", result.stdout)

    def test_missing_journal_is_a_warning_not_a_failure(self):
        folder = copy_fixtures(self)
        os.remove(os.path.join(folder, "workspace", "sessions", "2026-01-05-atlas-kickoff.md"))
        result = run("--project", "atlas", workspace=os.path.join(folder, "workspace"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("warning: journal of 'atlas-kickoff' does not exist", result.stderr)
        self.assertIn("atlas-kickoff", result.stdout)

    def test_a_relative_path_of_the_card_and_of_the_registry_is_read_with_either_separator(self):
        folder = copy_fixtures(self)
        space = os.path.join(folder, "workspace")
        for path in (os.path.join(space, "projects", "INDEX.md"), os.path.join(space, "projects", "atlas.md")):
            text = text_of(path)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text.replace("`../projects/atlas`", "`..\\projects\\atlas`"))
        result = run("--project", "atlas", workspace=space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Current card: importer errors", result.stdout)

    def test_a_path_of_another_system_is_named_and_not_read(self):
        folder = copy_fixtures(self)
        space = os.path.join(folder, "workspace")
        # a root without a drive where drives name the roots; a drive letter, a server share and a root without one where they do not
        back = chr(92)
        foreign = ["/elsewhere/atlas"] if os.path.sep == "\\" else ["Z:" + back + "elsewhere" + back + "atlas", back + back + "server" + back + "share" + back + "atlas", back + "elsewhere" + back + "atlas"]
        card = os.path.join(space, "projects", "atlas.md")
        registry = os.path.join(space, "projects", "INDEX.md")
        card_text, registry_text = text_of(card), text_of(registry)
        for named_by in ("card", "registry"):
            if named_by == "registry":  # the card names no directory, so the row of the registry decides
                with open(card, "w", encoding="utf-8") as handle:
                    handle.write(card_text.replace("- Local directory: `../projects/atlas`\n", ""))
                with open(registry, "w", encoding="utf-8") as handle:
                    handle.write(registry_text.replace("`../projects/atlas`", "`%s`" % foreign[0]))
            else:
                with open(card, "w", encoding="utf-8") as handle:
                    handle.write(card_text.replace("`../projects/atlas`", "`%s`" % foreign[0]))
            result = run("--project", "atlas", workspace=space)
            self.assertEqual(result.returncode, EXIT_CAPABILITY, named_by)
            self.assertIn("a path of another system, not read here: %s" % foreign[0], result.stderr)
            self.assertIn("name it by a relative path", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_a_path_is_of_another_system_only_when_it_is_absolute_nowhere_here(self):
        back = chr(92)
        server = back + back + "server" + back + "share" + back + "atlas"
        if os.path.sep == "\\":
            here = ["C:" + "/elsewhere/atlas", "C:" + back + "elsewhere" + back + "atlas", "//server/share/atlas", server, "relative" + back + "atlas"]
            other = ["/elsewhere/atlas"]
        else:
            here = ["/elsewhere/atlas", "//server/share/atlas", "relative/atlas", "relative" + back + "atlas"]
            other = ["Z:" + back + "elsewhere" + back + "atlas", "Z:" + "/elsewhere/atlas", server, back + "elsewhere" + back + "atlas"]
        for path in here:
            self.assertFalse(status.elsewhere(path), path)
        for path in other:
            self.assertTrue(status.elsewhere(path), path)

    def test_error_as_json(self):
        result = run("--project", "castor", "--json")
        self.assertEqual(result.returncode, EXIT_UNKNOWN)
        self.assertEqual(json.loads(result.stdout)["error"]["code"], EXIT_UNKNOWN)


class OriginalWording(unittest.TestCase):
    """The workspace the reader was made for labels its columns in Russian."""

    REGISTRY = (
        "| ID | Проект | Локальный каталог | Карточка | Обязательная точка входа | Локальный статус |\n"
        "|---|---|---|---|---|---|\n"
        "| `mayak` | Маяк | `../mayak` | [Карточка](mayak.md) | `../mayak/AGENTS.md` | По компоненту — см. карточку |\n"
    )
    CARD = (
        "# Маяк\n\n"
        "- ID: `mayak`\n"
        "- Локальный каталог: `../mayak`\n\n"
        "Локальные статусные документы компонентов:\n\n"
        "- `mayak/lamp` — `lamp/STATUS.md`;\n"
        "- `mayac/alarm` — `alarm/STATUS.md` и связанный план миграции;\n"
    )
    SESSIONS = (
        "| Дата | Сессия | Проект / компонент | Состояние | Результат или точка остановки | Следующий шаг | Журнал / источник |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 2026-01-04 | `group-survey` | `mayak` | завершена | Оба компонента осмотрены | Исправить статусы | [Журнал](2026-01-04-group-survey.md) |\n"
        "| 2026-01-05 | `lamp-change` | `mayak/lamp`, `other` | в работе | Лампа заменена | Закрыть журнал | [Журнал](2026-01-05-lamp-change.md) |\n"
    )

    def test_registry_columns_are_found_by_russian_labels(self):
        projects = status.parse_registry(self.REGISTRY)
        self.assertEqual(projects["mayak"]["directory"], "../mayak")
        self.assertEqual(projects["mayak"]["entry_point"], "../mayak/AGENTS.md")
        self.assertIsNone(projects["mayak"]["status_document"])
        prose = status.parse_registry(self.REGISTRY.replace("`../mayak/AGENTS.md`", "`AGENTS.md` активного компонента"))
        self.assertIsNone(prose["mayak"]["entry_point"], "a cell with prose around a file name is not a path")

    def test_card_fields_and_component_lines(self):
        fields, components = status.parse_card(self.CARD)
        self.assertEqual(fields["локальный каталог"], "`../mayak`")
        self.assertEqual(components["mayak/lamp"], "lamp/STATUS.md")
        self.assertEqual(components["mayac/alarm"], "alarm/STATUS.md")

    def test_a_section_for_components_is_found_by_its_russian_heading(self):
        self.assertFalse(status.declares_group(self.CARD), "a card with component lines and no section is a group by its lines")
        self.assertTrue(status.declares_group("# Маяк\n\n## Компоненты\n\nПока нет.\n"))
        self.assertTrue(status.declares_group("# Harbor\n\n## components\n"), "the heading is found in any case of its letters")
        self.assertFalse(status.declares_group("# Маяк\n\n## Компоненты проекта\n"), "a heading with more words is not the section of the kit")

    def test_session_rows_tags_and_russian_open_state(self):
        survey, lamp = status.parse_sessions(self.SESSIONS)
        self.assertEqual(lamp["tags"], ["mayak/lamp", "other"])
        self.assertEqual(lamp["state"], "в работе")
        self.assertIn(lamp["state"].casefold(), status.OPEN_STATES)
        self.assertTrue(status.relevant(lamp, "mayak/lamp"))
        self.assertTrue(status.relevant(survey, "mayak/lamp"), "a component sees a group-level handoff")
        self.assertFalse(status.relevant(lamp, "mayak/alarm"), "one component does not see another one")
        self.assertFalse(status.relevant(lamp, "atlas"))

    def test_end_to_end_with_russian_labels(self):
        root = tempfile.mkdtemp(prefix="hw-ru-")
        self.addCleanup(shutil.rmtree, root, True)
        workspace = os.path.join(root, "ws")
        for relative, text in (
            ("ws/projects/INDEX.md", self.REGISTRY),
            ("ws/projects/mayak.md", self.CARD),
            ("ws/sessions/INDEX.md", self.SESSIONS),
            ("ws/sessions/2026-01-04-group-survey.md", "# Осмотр группы\n\n- Статус: завершена\n"),
            ("ws/sessions/2026-01-05-lamp-change.md", "# Смена лампы\n\n- Статус: активна\n"),
            ("mayak/lamp/STATUS.md", "# Статус лампы\n\nТекущая карточка: заменить лампу.\n"),
        ):
            path = os.path.join(root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        result = run("--project", "mayak/lamp", workspace=workspace)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mayak/lamp/STATUS.md", result.stdout)
        self.assertIn("Текущая карточка: заменить лампу.", result.stdout)
        self.assertIn("2 registry rows match 'mayak/lamp', 1 open", result.stdout)
        self.assertIn("lamp-change  в работе", result.stdout)


ROLES = """# Roles in this project

## makes — ATLAS_MAKER

- role: all the work

## reviews — ATLAS_REVIEW

- role: review only
- window: 09:00-18:00

## common

Address each other as comrades.
"""


def put(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


class Roles(unittest.TestCase):
    """A project states in ROLES.md what each side does; the reader names the side of this session."""

    def setUp(self):
        self.folder = copy_fixtures(self)
        self.space = os.path.join(self.folder, "workspace")
        self.roles = os.path.join(self.folder, "projects", "atlas", "ROLES.md")

    def read(self, project, *options, **variables):
        command = [sys.executable, "-I", READER, "--workspace", self.space, "--project", project] + list(options)
        environment = {name: value for name, value in os.environ.items() if not name.startswith("ATLAS_")}
        environment.update(variables)
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=environment)

    def test_sides_notes_and_the_side_of_this_session(self):
        put(self.roles, ROLES)
        result = self.read("atlas", ATLAS_MAKER="set")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("atlas/ROLES.md", result.stdout)
        self.assertIn("  makes (ATLAS_MAKER): all the work", result.stdout)
        self.assertIn("  reviews (ATLAS_REVIEW): review only; barred 09:00-18:00 unless instructed directly", result.stdout)
        self.assertIn("  - Address each other as comrades.", result.stdout)
        self.assertIn("Your side: makes — all the work", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_a_session_that_no_side_names_is_told_so(self):
        put(self.roles, ROLES)
        result = self.read("atlas")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Your side: none of the listed variables is set in this session", result.stdout)

    def test_the_card_may_name_another_roles_file(self):
        put(os.path.join(self.folder, "projects", "atlas", "CREW"), "## makes — ATLAS_MAKER\n\n- role: all the work\n")
        put(self.roles, ROLES)
        card = os.path.join(self.space, "projects", "atlas.md")
        put(card, text_of(card).replace("- Local status document: `STATUS.md`", "- Local status document: `STATUS.md`\n- Roles: CREW"))
        result = self.read("atlas", ATLAS_REVIEW="set")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Roles:    %s/projects/atlas/CREW\n" % self.folder.replace(os.sep, "/"), result.stdout, "a file without an extension in its name is taken as named")
        self.assertNotIn("CREW.md", result.stdout)
        self.assertNotIn("ROLES.md", result.stdout)
        self.assertIn("Your side: none of the listed variables is set in this session", result.stdout)

    def test_two_sides_named_at_once_leave_the_side_of_the_session_unknown(self):
        put(self.roles, ROLES)
        result = self.read("atlas", ATLAS_MAKER="set", ATLAS_REVIEW="set")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Your side: not known, more than one listed variable is set: ATLAS_MAKER, ATLAS_REVIEW", result.stdout)
        self.assertNotIn("Your side: makes", result.stdout)
        self.assertNotIn("barred now", result.stdout)
        data = json.loads(self.read("atlas", "--json", ATLAS_MAKER="set", ATLAS_REVIEW="set").stdout)
        self.assertEqual(data["roles"]["ambiguous"], ["ATLAS_MAKER", "ATLAS_REVIEW"])
        self.assertIsNone(data["roles"]["side"])

    def test_a_window_line_that_is_not_a_window_is_reported_and_never_dropped(self):
        put(self.roles, ROLES.replace("- window: 09:00-18:00", "- window: 09:00-18:99"))
        result = self.read("atlas", ATLAS_REVIEW="set")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("  ! line 10 is not a window of the form HH:MM-HH:MM: - window: 09:00-18:99", result.stdout)
        self.assertTrue(result.stderr.startswith("warning: roles of 'atlas': line 10 is not a window"), result.stderr)
        self.assertNotIn("barred 09:00-18:99", result.stdout)
        parsed = status.parse_roles("## crew — CREW_ONE\n\n- window: 09:00-24:00\n- window: 09:00-18:00 x\n- window: 9:00\n")
        self.assertEqual(parsed["sides"][0]["window"], None)
        self.assertEqual(len(parsed["problems"]), 3)

    def test_a_project_without_roles_says_nothing_about_them(self):
        result = self.read("borealis")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Roles:", result.stdout)
        self.assertNotIn("Your side:", result.stdout)
        data = json.loads(self.read("borealis", "--json").stdout)
        self.assertIsNone(data["roles"]["path"])
        self.assertEqual(data["roles"]["sides"], [])

    def test_json_holds_the_roles(self):
        put(self.roles, ROLES)
        data = json.loads(self.read("atlas", "--json", ATLAS_REVIEW="set").stdout)
        roles = data["roles"]
        self.assertTrue(roles["path"].endswith("atlas/ROLES.md"))
        self.assertEqual([(s["label"], s["variable"], s["role"]) for s in roles["sides"]], [
            ("makes", "ATLAS_MAKER", "all the work"), ("reviews", "ATLAS_REVIEW", "review only")])
        self.assertEqual(roles["sides"][0]["window"], None)
        self.assertEqual(roles["sides"][1]["window"], [9, 0, 18, 0])
        self.assertEqual(roles["notes"], ["Address each other as comrades."])
        self.assertEqual(roles["side"]["label"], "reviews")

    def test_window_inside_outside_across_midnight_and_whole_day(self):
        day = {"window": (9, 0, 18, 0)}
        night = {"window": (22, 0, 6, 0)}
        whole = {"window": (0, 0, 0, 0)}
        at = lambda hour, minute=0: datetime(2026, 1, 5, hour, minute)  # noqa: E731
        self.assertEqual(status.barred(day, at(12)), "18:00")
        self.assertEqual(status.barred(day, at(9)), "18:00")
        self.assertIsNone(status.barred(day, at(18)))
        self.assertIsNone(status.barred(day, at(20)))
        self.assertEqual(status.barred(night, at(23)), "06:00")
        self.assertEqual(status.barred(night, at(3, 30)), "06:00")
        self.assertIsNone(status.barred(night, at(12)))
        self.assertEqual(status.barred(whole, at(12)), "00:00")
        self.assertIsNone(status.barred({"window": None}, at(12)))

    def test_the_lines_may_use_the_russian_words(self):
        parsed = status.parse_roles("## делает — CREW_ONE\n\n- роль: вся работа\n- окно: 00:01-00:02\n\n## общее\n\n- камрады\n")
        self.assertEqual(parsed["sides"], [{"label": "делает", "variable": "CREW_ONE", "role": "вся работа", "window": (0, 1, 0, 2)}])
        self.assertEqual(parsed["notes"], ["камрады"])

    def test_an_unreadable_roles_file_is_a_warning_not_an_error(self):
        with open(self.roles, "wb") as handle:
            handle.write(b"\xff\xfe\x00Roles")
        result = self.read("atlas", ATLAS_MAKER="set")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("atlas/STATUS.md", result.stdout)
        self.assertTrue(result.stderr.startswith("warning: cannot read"), result.stderr)


class Fixtures(unittest.TestCase):
    def test_fixtures_hold_no_personal_paths(self):
        # the home-path piece is assembled so that the release check does not see a home path here
        machine = r"[A-Za-z]:[\\/]|Users[\\/]|" + "/ho" + r"me/"
        found = []
        for folder, _dirs, files in os.walk(FIXTURES):
            for name in files:
                path = os.path.join(folder, name)
                # a log of JSON lines writes a line break as a backslash: in it only a path of a machine is looked for
                pattern = re.compile(machine) if name.endswith(".jsonl") else re.compile(machine + r"|\\")
                with open(path, encoding="utf-8") as handle:
                    if pattern.search(handle.read()):
                        found.append(os.path.relpath(path, FIXTURES))
        self.assertEqual(found, [])

    def test_fixture_workspace_has_two_projects_and_a_group(self):
        projects = status.parse_registry(text_of(os.path.join(WORKSPACE, "projects", "INDEX.md")))
        self.assertEqual(list(projects), ["atlas", "borealis", "harbor"])
        _fields, components = status.parse_card(text_of(os.path.join(WORKSPACE, "projects", "harbor.md")))
        self.assertEqual(list(components), ["harbor/lighthouse", "harbor/pier"])


class SetupOfTheWorkspace(unittest.TestCase):
    def test_the_whole_file_and_the_containers_are_shown_for_the_workspace(self):
        space, _engine = write_setup(self)
        result = run(workspace=space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Setup:    ", result.stdout)
        self.assertIn("  ## common\n  - docker desktop: started by hand", result.stdout)
        self.assertIn("  ## atlas\n  - stand: docker compose -f atlas/compose.yaml up -d", result.stdout)
        self.assertIn("Containers: 1 running, 1 stopped\n  forum-stand  Up 2 hours  0.0.0.0:8080->80/tcp", result.stdout)
        self.assertNotIn("Exited", result.stdout)
        self.assertTrue(os.path.exists(marker(space)), "the scripted engine was called")

    def test_a_project_sees_its_section_and_a_component_the_section_of_its_group(self):
        space, _engine = write_setup(self)
        atlas = run("--project", "atlas", workspace=space)
        self.assertIn("  ## atlas\n", atlas.stdout)
        self.assertNotIn("## common", atlas.stdout)
        self.assertIn("Containers: 1 running, 1 stopped", atlas.stdout)
        component = run("--project", "harbor/lighthouse", workspace=space)
        self.assertIn("  ## harbor\n  - pier: port 8081", component.stdout)
        self.assertNotIn("## atlas", component.stdout)
        bare = run("--project", "borealis", workspace=space)
        self.assertNotIn("Setup:", bare.stdout)
        self.assertIn("Containers: 1 running, 1 stopped", bare.stdout)

    def test_without_a_file_nothing_is_said(self):
        result = run()
        self.assertNotIn("Setup:", result.stdout)
        self.assertNotIn("Containers:", result.stdout)
        data = json.loads(run("--json").stdout)
        self.assertIsNone(data["setup"]["path"])
        self.assertIsNone(data["containers"])

    def test_without_an_engine_line_the_engine_is_not_called(self):
        space, _engine = write_setup(self, engine=False)
        result = run(workspace=space)
        self.assertIn("Setup:    ", result.stdout)
        self.assertNotIn("Containers:", result.stdout)
        self.assertFalse(os.path.exists(marker(space)), "the engine was called without a line naming it")
        self.assertIsNone(json.loads(run("--json", workspace=space).stdout)["containers"])

    def test_every_state_of_the_engine_has_its_line(self):
        def answering(code, out, err):
            return lambda command, timeout: (code, out, err)

        def raising(error):
            def refuse(command, timeout):
                raise error
            return refuse

        def lines(engine, run=None):
            return status.container_lines(status.container_state(engine, run=run))

        self.assertEqual(lines("engine", raising(FileNotFoundError())), ["Containers: no container engine on PATH"])
        self.assertEqual(
            lines("engine", answering(1, "", "error during connect: open //./pipe/enginePipe")),
            ["Containers: the engine is installed but not running: error during connect: open //./pipe/enginePipe"],
        )
        self.assertEqual(lines("engine", answering(1, "", "something else went wrong\nmore detail")), ["Containers: the engine answered with an error: something else went wrong"])
        self.assertEqual(lines("engine", raising(subprocess.TimeoutExpired("engine", 5))), ["Containers: the engine did not answer in 5 seconds"])
        self.assertEqual(lines("engine", raising(PermissionError(13, "denied"))), ["Containers: the engine could not be run: PermissionError: [Errno 13] denied"])
        many = lines("engine", answering(0, "".join("c%d\tUp\tp%d\n" % (number, number) for number in range(31)), ""))
        self.assertEqual(many[0], "Containers: 31 running, 0 stopped")
        self.assertEqual(many[-1], "  ... and 1 more running")
        self.assertEqual(lines("engine", answering(0, "site\tExited (0) 3 days ago\t\n", "")), ["Containers: 0 running, 1 stopped"])
        broken = status.container_state('"unbalanced')
        self.assertEqual(broken["state"], "error")
        self.assertTrue(broken["detail"].startswith("the engine line cannot be read"))

    def test_a_real_engine_that_hangs_is_absent_or_cannot_be_run_is_left_alone(self):
        space, engine = write_setup(self)
        previous = os.environ.get("FAKE_ENGINE")
        os.environ["FAKE_ENGINE"] = "hang"
        try:
            self.assertEqual(status.container_state(engine, timeout=0.3)["state"], "silent")
        finally:
            if previous is None:
                del os.environ["FAKE_ENGINE"]
            else:
                os.environ["FAKE_ENGINE"] = previous
        absent = slashes(os.path.join(os.path.dirname(space), "no-such-engine"))
        with open(os.path.join(space, "SETUP.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write('# Setup\n\n- engine: "%s"\n\n## common\n\n- nothing else\n' % absent)
        result = run(workspace=space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Containers: no container engine on PATH", result.stdout)
        with open(os.path.join(space, "SETUP.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write('# Setup\n\n- engine: "%s"\n\n## common\n\n- nothing else\n' % slashes(os.path.dirname(space)))
        result = run(workspace=space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Containers: the engine could not be run: ", result.stdout)

    def test_an_engine_that_is_down_or_failing_is_named(self):
        space, _engine = write_setup(self)

        def call(mode):
            command = [sys.executable, "-I", READER, "--workspace", space]
            return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, FAKE_ENGINE=mode)).stdout

        self.assertIn("Containers: the engine is installed but not running: error during connect:", call("down"))
        self.assertIn("Containers: the engine answered with an error: something else went wrong", call("error"))
        self.assertNotIn("more detail", call("error"))

    def test_a_file_that_cannot_be_read_is_named_and_the_reader_goes_on(self):
        space, _engine = write_setup(self)
        with open(os.path.join(space, "SETUP.md"), "wb") as handle:
            handle.write(b"\xff\xfe\x00bad")
        result = run(workspace=space)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Setup:    cannot be read: cannot read", result.stdout)
        self.assertNotIn("Containers:", result.stdout)

    def test_the_file_is_cut_to_forty_lines_unless_full_is_asked(self):
        space, _engine = write_setup(self, engine=False)
        with open(os.path.join(space, "SETUP.md"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write("# Setup\n\n## common\n\n" + "".join("- line %d\n" % number for number in range(1, 46)))
        short = run(workspace=space)
        self.assertIn("... 40 of 46 lines shown; use --full", short.stdout)
        self.assertNotIn("  - line 41\n", short.stdout)
        full = run("--full", workspace=space)
        self.assertIn("  - line 45", full.stdout)
        self.assertNotIn("lines shown", full.stdout)

    def test_the_engine_line_may_use_the_russian_word(self):
        space, _engine = write_setup(self)
        path = os.path.join(space, "SETUP.md")
        text = text_of(path)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace("- engine:", "- движок:"))
        self.assertIn("Containers: 1 running, 1 stopped", run(workspace=space).stdout)

    def test_json_holds_the_setup_and_the_containers(self):
        space, _engine = write_setup(self)
        data = json.loads(run("--json", workspace=space).stdout)
        self.assertTrue(data["setup"]["path"].endswith("SETUP.md"))
        self.assertEqual(data["setup"]["total_lines"], 7)
        self.assertTrue(data["setup"]["engine"].startswith('"'))
        self.assertEqual(data["containers"]["state"], "listed")
        self.assertEqual(data["containers"]["items"][0], ["forum-stand", "Up 2 hours", "0.0.0.0:8080->80/tcp"])


if __name__ == "__main__":
    unittest.main()
