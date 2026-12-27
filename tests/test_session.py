"""Checks of the session tool: a row opened and closed by one command.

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
SESSION = os.path.join(ROOT, "tools", "session.py")
READER = os.path.join(ROOT, "tools", "status.py")

GOAL = "Check that a row is opened and closed"
RESULT = "The row was opened and closed"
FOLLOWING = "Run it in a real session"
RUSSIAN_GOAL = "Проверить, что строка открывается и закрывается"

RUSSIAN_REGISTRY = """# Реестр сессий

Состояния: `в работе`, `ожидает пользователя`, `завершена`, `заблокирована`.

| Дата | Сессия | Проект / компонент | Состояние | Результат или точка остановки | Следующий шаг | Журнал / источник |
|---|---|---|---|---|---|---|
| 2026-12-20 | `earlier` | `demo` | завершена | Было сделано раньше | — | [Журнал](2026-12-20-earlier.md) |
"""
RUSSIAN_TEMPLATE = """# <Название задачи>

- Дата: YYYY-MM-DD
- Проект: <ID из projects/INDEX.md / вне реестра / несколько ID>
- Статус: <активна / ожидает пользователя / завершена>
- Цель: <проверяемый результат>
- Область работ: <каталоги и файлы>

## Ход работы

<Только значимые находки.>
"""
RUSSIAN_STATUS = """# Текущее состояние

Обновлено: 2026-12-20

## Активные задачи

- Прежняя задача. [Журнал](sessions/2026-12-20-earlier.md)

## Последний результат

Прежний результат.

## Блокировки и противоречия

Открытых нет.
"""


def call(script, *arguments, cwd=None):
    command = [sys.executable, "-I", script] + list(arguments)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", cwd=cwd)


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def slashes(path):
    return path.replace(os.sep, "/")


def today():
    return time.strftime("%Y-%m-%d")


def without(text, *parts):
    """The lines of a file without those that hold a part."""
    return [line for line in text.splitlines() if not any(part in line for part in parts)]


class Cycle(unittest.TestCase):
    """A workspace made by the kit, with the files of the protocol in one language."""

    russian = False
    goal = GOAL

    def setUp(self):
        folder = tempfile.mkdtemp(prefix="hw-session-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.space = os.path.join(folder, "space")
        result = call(KIT, "init", self.space)
        self.assertEqual(result.returncode, 0, result.stderr)
        if self.russian:
            write(os.path.join(self.space, "sessions", "INDEX.md"), RUSSIAN_REGISTRY)
            write(os.path.join(self.space, "sessions", "TEMPLATE.md"), RUSSIAN_TEMPLATE)
            write(os.path.join(self.space, "STATUS.md"), RUSSIAN_STATUS)
        self.registry = os.path.join(self.space, "sessions", "INDEX.md")
        self.status = os.path.join(self.space, "STATUS.md")

    def path(self, *arguments):
        return ["--workspace", self.space] + list(arguments)

    def begin(self, name="trial", **options):
        arguments = ["start", "--name", name, "--goal", self.goal]
        for option in ("project", "area", "next"):
            if option in options:
                arguments += ["--" + option, options.pop(option)]
        self.assertFalse(options)
        return call(SESSION, *self.path(*arguments))

    def end(self, name="trial", result=RESULT):
        return call(SESSION, *self.path("close", "--name", name, "--result", result, "--next", FOLLOWING))

    def journal(self, name="trial"):
        return os.path.join(self.space, "sessions", "%s-%s.md" % (today(), name))

    def rows(self):
        return [line for line in text_of(self.registry).splitlines() if line.startswith("| 20")]

    def rest(self, text):
        """The lines of the status file apart from what a start and a close are allowed to touch, empty lines aside."""
        return [line for line in without(text, "%s-trial.md" % today(), "Nothing is recorded yet") if line.strip()]

    def assertRefused(self, result, code, written):
        self.assertEqual(result.returncode, code, result.stderr)
        for path in written:
            self.assertFalse(os.path.exists(path), slashes(path))


class EnglishCycle(Cycle):
    def test_start_makes_the_journal_the_row_and_the_task(self):
        before = text_of(self.registry)
        result = self.begin(project="demo/one, atlas", area="tools and tests", **{"next": "close the row"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(slashes(self.journal()), result.stdout)
        journal = text_of(self.journal()).splitlines()
        self.assertEqual(journal[:7], [
            "# " + GOAL, "",
            "- Date: " + today(), "- Project: demo/one, atlas", "- State: in progress",
            "- Goal: " + GOAL, "- Area of work: tools and tests",
        ])
        row = "| %s | `trial` | `demo/one`, `atlas` | in progress | %s | close the row | [Journal](%s-trial.md) |" % (today(), GOAL, today())
        self.assertEqual(text_of(self.registry), before.rstrip("\n") + "\n" + row + "\n")
        state = text_of(self.status).splitlines()
        self.assertEqual(state[2], "Updated: " + today())
        self.assertEqual(state[state.index("## Active tasks") + 2], "- %s [Journal](sessions/%s-trial.md)" % (GOAL, today()))
        self.assertNotIn("Nothing is active", text_of(self.status))
        shown = call(READER, "--workspace", self.space)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("Open sessions: 1", shown.stdout)
        self.assertIn(GOAL, shown.stdout)

    def test_close_sets_the_row_the_journal_and_the_task(self):
        self.assertEqual(self.begin(project="demo").returncode, 0)
        journal, before_rows, before_status = text_of(self.journal()), self.rows(), text_of(self.status)
        result = self.end()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Closed:  trial", result.stdout)
        self.assertIn("moved to the last result", result.stdout)
        self.assertEqual(self.rows()[-1], "| %s | `trial` | `demo` | completed | %s | %s | [Journal](%s-trial.md) |" % (
            today(), RESULT, FOLLOWING, today()))
        self.assertEqual(self.rows()[:-1], before_rows[:-1])
        self.assertEqual(without(text_of(self.journal()), "- State:"), without(journal, "- State:"))
        self.assertIn("- State: completed", text_of(self.journal()).splitlines())
        state = text_of(self.status)
        self.assertNotIn("sessions/%s-trial.md" % today(), state.split("## Last result")[0])
        self.assertEqual(state.split("## Last result")[1].splitlines()[2], "%s [Journal](sessions/%s-trial.md)" % (RESULT, today()))
        self.assertNotIn("Nothing is recorded yet", state)
        self.assertEqual(self.rest(state), self.rest(before_status))
        shown = call(READER, "--workspace", self.space)
        self.assertIn("Open sessions: 0", shown.stdout)

    def test_a_name_whose_row_is_closed_gets_a_number(self):
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.begin().returncode, 0)
        self.assertEqual(self.end().returncode, 0)
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Session: trial-2", result.stdout)
        self.assertTrue(os.path.isfile(self.journal("trial-2")))
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.end("trial-2").returncode, 0)


class RussianCycle(Cycle):
    russian = True
    goal = RUSSIAN_GOAL

    def test_start_makes_the_journal_the_row_and_the_task(self):
        before = text_of(self.registry)
        result = self.begin(project="demo/one, atlas", area="инструменты", **{"next": "закрыть строку"})
        self.assertEqual(result.returncode, 0, result.stderr)
        journal = text_of(self.journal()).splitlines()
        self.assertEqual(journal[:7], [
            "# " + RUSSIAN_GOAL, "",
            "- Дата: " + today(), "- Проект: demo/one, atlas", "- Статус: в работе",
            "- Цель: " + RUSSIAN_GOAL, "- Область работ: инструменты",
        ])
        row = "| %s | `trial` | `demo/one`, `atlas` | в работе | %s | закрыть строку | [Журнал](%s-trial.md) |" % (today(), RUSSIAN_GOAL, today())
        self.assertEqual(text_of(self.registry), before.rstrip("\n") + "\n" + row + "\n")
        state = text_of(self.status).splitlines()
        self.assertEqual(state[2], "Обновлено: " + today())
        self.assertEqual(state[state.index("## Активные задачи") + 2], "- %s [Журнал](sessions/%s-trial.md)" % (RUSSIAN_GOAL, today()))
        shown = call(READER, "--workspace", self.space)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("Open sessions: 1", shown.stdout)

    def test_close_sets_the_row_the_journal_and_the_task(self):
        self.assertEqual(self.begin(project="demo").returncode, 0)
        journal, before_rows, before_status = text_of(self.journal()), self.rows(), text_of(self.status)
        self.assertEqual(self.end().returncode, 0)
        self.assertEqual(self.rows()[:-1], before_rows[:-1])
        self.assertEqual(self.rows()[-1], "| %s | `trial` | `demo` | завершена | %s | %s | [Журнал](%s-trial.md) |" % (
            today(), RESULT, FOLLOWING, today()))
        self.assertEqual(without(text_of(self.journal()), "- Статус:"), without(journal, "- Статус:"))
        self.assertIn("- Статус: завершена", text_of(self.journal()).splitlines())
        state = text_of(self.status)
        self.assertNotIn("sessions/%s-trial.md" % today(), state.split("## Последний результат")[0])
        self.assertEqual(state.split("## Последний результат")[1].splitlines()[2], "%s [Журнал](sessions/%s-trial.md)" % (RESULT, today()))
        self.assertEqual(self.rest(state), self.rest(before_status))
        shown = call(READER, "--workspace", self.space)
        self.assertIn("Open sessions: 0", shown.stdout)

    def test_a_name_whose_row_is_closed_gets_a_number(self):
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.begin().returncode, 0)
        self.assertEqual(self.end().returncode, 0)
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Session: trial-2", result.stdout)
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual(self.end("trial-2").returncode, 0)


class Refusals(Cycle):
    def test_close_keeps_the_paragraphs_of_the_last_result_as_they_were(self):
        state = text_of(self.status).replace(
            "Nothing is recorded yet.",
            "First paragraph of an earlier result.\n\nSecond paragraph of an earlier result.\n\nThird paragraph.")
        write(self.status, state)
        self.assertEqual(self.begin().returncode, 0)
        self.assertEqual(self.end().returncode, 0)
        section = text_of(self.status).split("## Last result")[1].split("## Blockers")[0]
        self.assertEqual(section, "\n\n%s [Journal](sessions/%s-trial.md)\n\nFirst paragraph of an earlier result.\n\n"
                         "Second paragraph of an earlier result.\n\nThird paragraph.\n\n" % (RESULT, today()))
    def test_the_second_open_row_of_a_name_is_refused(self):
        self.assertEqual(self.begin().returncode, 0)
        registry, status = text_of(self.registry), text_of(self.status)
        result = self.begin()
        self.assertRefused(result, 4, [self.journal("trial-2")])
        self.assertIn("open row already", result.stderr)
        self.assertEqual(text_of(self.registry), registry)
        self.assertEqual(text_of(self.status), status)

    def test_a_numbered_name_that_belongs_to_an_open_row_is_refused(self):
        registry = text_of(self.registry).rstrip("\n") + "\n| 2026-12-21 | `trial-2` | `demo` | in progress | Orphan | — | — |\n"
        write(self.registry, registry)
        write(self.journal(), "# An old journal of the same name\n")
        result = self.begin()  # the journal is taken, and the name with a number belongs to an open row
        self.assertRefused(result, 4, [self.journal("trial-2"), self.journal("trial-3")])
        self.assertIn("open row already", result.stderr)
        self.assertEqual(text_of(self.registry), registry)

    def test_close_without_an_open_row_changes_nothing(self):
        registry, status = text_of(self.registry), text_of(self.status)
        result = call(SESSION, *self.path("close", "--name", "nobody", "--result", RESULT, "--next", FOLLOWING))
        self.assertEqual(result.returncode, 5)
        self.assertEqual(text_of(self.registry), registry)
        self.assertEqual(text_of(self.status), status)
        self.assertEqual(self.begin().returncode, 0)
        self.assertEqual(self.end().returncode, 0)
        registry, status = text_of(self.registry), text_of(self.status)
        result = self.end()
        self.assertEqual(result.returncode, 5)
        self.assertIn("already", result.stderr)
        self.assertEqual(text_of(self.registry), registry)
        self.assertEqual(text_of(self.status), status)

    def test_a_text_with_a_table_bar_is_refused_before_anything_is_written(self):
        registry, status = text_of(self.registry), text_of(self.status)
        self.assertRefused(self.begin(project="demo", area="tools | tests"), 4, [self.journal()])
        self.assertRefused(self.begin(project="demo", **{"next": "a | b"}), 4, [self.journal()])
        self.assertEqual(text_of(self.registry), registry)
        self.assertEqual(self.begin(project="demo").returncode, 0)
        registry, status = text_of(self.registry), text_of(self.status)
        result = call(SESSION, *self.path("close", "--name", "trial", "--result", "done |", "--next", FOLLOWING))
        self.assertEqual(result.returncode, 4)
        self.assertEqual(text_of(self.registry), registry)
        self.assertEqual(text_of(self.status), status)

    def test_a_name_or_a_project_that_is_not_valid_is_refused(self):
        self.assertRefused(self.begin("Trial Run"), 4, [self.journal("Trial Run")])
        self.assertRefused(self.begin(project="Demo"), 4, [self.journal()])

    def test_the_workspace_is_found_at_or_above_the_current_directory(self):
        below = os.path.join(self.space, "sessions", "deeper")
        os.makedirs(below)
        result = call(SESSION, "start", "--name", "trial", "--goal", GOAL, cwd=below)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.isfile(self.journal()))
        result = call(SESSION, "close", "--name", "trial", "--result", RESULT, "--next", FOLLOWING, cwd=below)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_without_a_workspace_around_nothing_is_done(self):
        registry = text_of(self.registry)
        result = call(SESSION, "start", "--name", "trial", "--goal", GOAL, cwd=os.path.dirname(self.space))
        self.assertEqual(result.returncode, 3)
        self.assertIn("--workspace", result.stderr)
        self.assertEqual(text_of(self.registry), registry)
        self.assertFalse(os.path.exists(self.journal()))


class Skills(unittest.TestCase):
    def test_init_installs_the_session_skill_with_its_places_filled_in(self):
        folder = tempfile.mkdtemp(prefix="hw-session-skill-")
        self.addCleanup(shutil.rmtree, folder, True)
        space = os.path.join(folder, "space")
        self.assertEqual(call(KIT, "init", space).returncode, 0)
        skill = text_of(os.path.join(space, ".agents", "skills", "workspace-session", "SKILL.md"))
        self.assertNotIn("TOOL_PATH", skill)
        self.assertNotIn("WORKSPACE_PATH", skill)
        self.assertIn(slashes(SESSION), skill)
        self.assertIn(slashes(space), skill)
        self.assertIn("name: workspace-session", skill)
        self.assertIn("start --name", skill)
        self.assertIn("close --name", skill)


if __name__ == "__main__":
    unittest.main()
