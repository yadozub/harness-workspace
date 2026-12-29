#!/usr/bin/env python3
"""Write the brief of a handoff: what is asked, where the state of the work is read, what the
receiving session may change and what it brings back.

The standard library only::

    python -I tools/handoff.py [--workspace <dir>] --goal "<text>" [--project <id>[,<id>...]] [--may "<path>"...] [--review] [--out <file>]

A session that is started from outside often runs without an approval on its
routine calls, so its brief has to say what it may change. By default that is
nothing but its own journal and its own row of the session registry; a path
given with ``--may`` is added to it. ``--review`` asks for a review and not for
work: the text then says what a review brings back. The brief names the command
of the reader, so that the receiving session takes the current state from its
output and not from a retelling; when a project states the roles of its sides,
the brief says so, and the reader names the side. How the brief reaches a
session is left to the harness.

Without ``--workspace`` the nearest workspace at or above the current
directory is taken. The registry decides the language of the text: one whose
columns are named in Russian gets a Russian brief, any other one an English
one.

Exit codes:
    0  written
    3  the folder is not a workspace
    4  the goal is empty, a path is empty or a project is not registered
    6  the output file cannot be written
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import session  # noqa: E402
import status  # noqa: E402

EXIT_BAD_INPUT = 4
READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "status.py")

TEXT = {
    "en": {
        "sender": "This is an automated handoff from a session that works in the workspace `{workspace}`.",
        "review": "The mode of the project: one side makes and the other reviews every result before it is published; your part is the review.",
        "asked": "What is asked",
        "state": "Where the state is read",
        "read": "Take the state from the reader and not from a retelling. Run the status reader for the whole workspace; it names the active tasks and the open sessions:",
        "read_project": "Take the state from the reader and not from a retelling. Run the status reader for each project named; it names the card, the status document and the latest handoffs:",
        "roles": "The project states the roles of its sides in a roles file; the reader names your side — follow it.",
        "may": "What may be changed",
        "nothing": "Nothing but your own journal and your own row of the session registry.",
        "listed": "Only what is listed, and your own journal and your own row of the session registry:",
        "never": "Without a direct instruction none of this is done: a commit or a publication, the deletion of a file, a folder or a session, a live operation — a deploy, a restart, a service stopped — and any spending.",
        "how": "How to work",
        "steps": "Open your row of the session registry with the skill `workspace-session`, keep your own journal and close the row when the result is in the journal. Leave the rows and the journals of other sessions alone. Settle a dispute about a fact by an experiment and not by voice; a disagreement that stays open is written down as open.",
        "back": "What comes back",
        "defects": "Defects, each with its file, its line and a way to reproduce it, and the checks you ran with their outcomes. When there is no defect, say so plainly.",
        "result": "The result; the checks you ran with their outcomes; the limits and the open questions; the next concrete step.",
    },
    "ru": {
        "sender": "Это автоматическая передача работы от сессии, которая работает в пространстве `{workspace}`.",
        "review": "Режим проекта: одна сторона делает, другая ревьюит каждый результат до публикации; твоя часть — ревью.",
        "asked": "Что просят",
        "state": "Где читать состояние",
        "read": "Бери состояние из читателя, а не из пересказа. Выполни читатель статуса для всего пространства: он называет активные задачи и открытые сессии:",
        "read_project": "Бери состояние из читателя, а не из пересказа. Выполни читатель статуса для каждого названного проекта: он называет карточку, статусный документ и последние передачи:",
        "roles": "Проект описывает роли своих сторон в файле ролей; читатель назовёт твою сторону — следуй ей.",
        "may": "Что можно менять",
        "nothing": "Ничего, кроме собственного журнала и собственной строки реестра.",
        "listed": "Только перечисленное, плюс собственные журнал и строка реестра:",
        "never": "Без прямого указания не делается ничто из этого: коммит и публикация, удаление файла, папки или сессии, живая операция — выкладка, перезапуск, остановка службы — и любая трата.",
        "how": "Как работать",
        "steps": "Открой свою строку реестра навыком `workspace-session`, веди собственный журнал и закрой строку, когда результат записан в журнале. Чужие строки и журналы не трогай. Спор о факте решай экспериментом, а не голосом; неразрешённое разногласие опиши как открытое.",
        "back": "Что вернуть",
        "defects": "Дефекты — с файлом, строкой и способом воспроизведения, — и выполненные проверки с исходами. Если дефектов нет, напиши это прямо.",
        "result": "Результат; выполненные проверки с исходами; ограничения и открытые вопросы; следующий конкретный шаг.",
    },
}


def quoted(path):
    """A path as it goes into a command line: forward slashes, in quotes when it holds a space."""
    shown = status.display(path)
    return '"%s"' % shown if " " in shown else shown


def has_roles(workspace, tags):
    """Whether one of the projects states the roles of its sides.

    Every project is resolved first, so that an unknown one is refused wherever it stands in the
    list; a roles file that cannot be read counts as none.
    """
    stated = False
    for tag in tags:
        try:
            project = status.resolve_project(workspace, tag)
        except status.ReaderError as error:
            raise session.SessionError(error.code, str(error))
        try:
            stated = stated or bool(status.role_state(project, {})["path"])
        except status.ReaderError:
            continue
    return stated


def compose(workspace, goal, tags, may, review, language):
    """The brief as one text."""
    words = TEXT[language]
    reader = quoted(READER)
    place = quoted(workspace)
    lines = [words["sender"].format(workspace=status.display(workspace))]
    if review:
        lines.append(words["review"])
    lines += ["", "## " + words["asked"], "", goal.strip(), "", "## " + words["state"], ""]
    if tags:
        lines.append(words["read_project"])
        lines.append("")
        lines += ["    python -I %s --workspace %s --project %s" % (reader, place, tag) for tag in tags]
        if has_roles(workspace, tags):
            lines += ["", words["roles"]]
    else:
        lines += [words["read"], "", "    python -I %s --workspace %s" % (reader, place)]
    lines += ["", "## " + words["may"], ""]
    if may:
        lines.append(words["listed"])
        lines += ["- `%s`" % status.display(item) for item in may]
    else:
        lines.append(words["nothing"])
    lines += ["", words["never"], "", "## " + words["how"], "", words["steps"], "", "## " + words["back"], "", words["defects" if review else "result"]]
    return "\n".join(lines) + "\n"


def write(args):
    workspace = session.workspace_from(args.workspace)
    if not (args.goal or "").strip():
        raise session.SessionError(EXIT_BAD_INPUT, "the goal is empty")
    tags = [tag.strip() for tag in (args.project or "").split(",") if tag.strip()]
    for tag in tags:
        if not session.TAG.match(tag):
            raise session.SessionError(EXIT_BAD_INPUT, "not a project id: %r" % tag)
    may = []
    for item in args.may or []:
        if not item.strip():
            raise session.SessionError(EXIT_BAD_INPUT, "a path given with --may is empty")
        may.append(item.strip() if os.path.isabs(item) else os.path.join(workspace, item.strip()))
    registry = session.read_text(os.path.join(workspace, "sessions", "INDEX.md"))
    language = "ru" if session.words_of(registry) is session.WORDS["ru"] else "en"
    text = compose(workspace, args.goal, tags, may, args.review, language)
    if args.out:
        session.write_text(args.out, text)
        return 0
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.stdout.write(text)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write the brief of a handoff from a Harness Workspace.")
    parser.add_argument("--workspace", default="", help="workspace directory (default: the nearest one at or above the current directory)")
    parser.add_argument("--goal", required=True, help="what is asked, in one text")
    parser.add_argument("--project", default="", help="project ids from projects/INDEX.md, separated by commas; a component after a slash")
    parser.add_argument("--may", action="append", help="a file or folder the receiving session may change, relative to the workspace or absolute; repeatable; without it nothing but its own journal and row")
    parser.add_argument("--review", action="store_true", help="a review is asked and not work: the brief says what a review brings back")
    parser.add_argument("--out", default="", help="write the brief to this file instead of standard output")
    args = parser.parse_args(argv)
    try:
        return write(args)
    except session.SessionError as error:
        print("error: %s" % error, file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
