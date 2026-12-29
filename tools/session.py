#!/usr/bin/env python3
"""Open and close a working session by the protocol of a workspace.

The standard library only::

    python -I tools/session.py [--workspace <dir>] start --name <name> --goal "<text>" [--project <id>[,<id>...]] [--area "<text>"] [--next "<text>"]
    python -I tools/session.py [--workspace <dir>] close --name <name> --result "<text>" --next "<text>"

``start`` claims a row before the first change to a shared file: it makes a
journal from the journal template of the workspace with its header lines
filled in, appends a row in the open state to ``sessions/INDEX.md`` and adds
the task to the active tasks of ``STATUS.md``. The body of the journal is
written by the session itself. A journal that exists already gets a number.

``close`` ends the session: its row takes the completed state with the result
and the next step, the state line of its journal follows, and the line of
``STATUS.md`` that points at the journal is replaced by the result in the
section of the last result. Only the three files of the protocol change, and
in them only what belongs to this session.

A project may state what each side does in a roles file, which ``status.py``
resolves under ``Roles``. ``start`` reads the roles of every project it
names: while the side whose variable is set in this session is inside its
window, the row is refused with code 7 until ``--instructed`` says that the
work was asked for directly. The role of the side is named in the output, so
that the session follows it. A line of the file that cannot be read holds the
row the same way, and a session in which more than one listed variable is set
is refused: its side is not known.

Without ``--workspace`` the nearest workspace at or above the current
directory is taken. The registry decides the language of what is written: one
whose columns are named in Russian gets Russian words, any other one English.

Exit codes:
    0  done
    3  the folder is not a workspace, or its template or status file is missing
    4  the name is not valid, a text would break the registry, the name has
       an open row already, or more than one open row carries it
    5  no open row of this session
    6  a file cannot be read or written, or a project named with ``--project``
       stands on a path that is absolute only on another system
    7  the side of this session is barred in a project it names, and the
       work was not asked for directly (``--instructed``)
"""

import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import status  # noqa: E402
import workspace  # noqa: E402

EXIT_NOT_WORKSPACE = 3
EXIT_BAD_INPUT = 4
EXIT_NO_ROW = 5
EXIT_IO = 6
EXIT_BARRED = 7

NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TAG = re.compile(r"^[a-z0-9][a-z0-9/-]*$")
TEXT = re.compile(r"^[^|\r\n]+$")  # what goes into a cell of the session registry: one line, no table bar
TITLE = re.compile(r"^#\s*<[^>]*>\s*$")
UPDATED = re.compile(r"^(Обновлено|Updated):\s*(\S+)(.*)$")
STATE_LINE = re.compile(r"^(-\s*)(статус|state|status)(\s*:\s*).*$", re.IGNORECASE | re.MULTILINE)
NOTHING_RECORDED = re.compile(r"^nothing is recorded yet\s*[.!]?\s*$", re.IGNORECASE)
DATE_LENGTH = len("YYYY-MM-DD")

WORKSPACE_FILES = ("STATUS.md", "sessions/INDEX.md", "projects/INDEX.md")

# the lines of a journal that start fills, by the labels its template may use
JOURNAL_LINES = (
    ("date", ("дата", "date")),
    ("project", ("проект", "project")),
    ("state", ("статус", "state", "status")),
    ("goal", ("цель", "goal")),
    ("area", ("область работ", "area of work")),
)
COLUMNS = ("date", "name", "project", "state", "result", "next", "journal")

ACTIVE_HEADING = re.compile(r"^##\s+(активные задачи|active tasks)\s*$", re.IGNORECASE)
RESULT_HEADING = re.compile(r"^##\s+(последний результат|last result)\s*$", re.IGNORECASE)

WORDS = {
    "ru": {"open": "в работе", "done": "завершена", "journal": "Журнал", "none": "—", "outside": "вне реестра"},
    "en": {"open": "in progress", "done": "completed", "journal": "Journal", "none": "—", "outside": "outside the registry"},
}


class SessionError(Exception):
    """An explicit failure; ``code`` is the process exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def display(path):
    return os.path.normpath(path).replace(os.sep, "/")


def workspace_from(argument):
    """The workspace that was given, or the nearest one at or above the current directory."""
    if argument:
        wanted = os.path.abspath(argument)
        if is_workspace(wanted):
            return wanted
        raise SessionError(EXIT_NOT_WORKSPACE, "not a workspace, it lacks one of %s: %s" % (", ".join(WORKSPACE_FILES), display(wanted)))
    current = os.getcwd()
    while not is_workspace(current):
        parent = os.path.dirname(current)
        if parent == current:
            raise SessionError(EXIT_NOT_WORKSPACE, "no workspace at or above %s; pass --workspace" % display(os.getcwd()))
        current = parent
    return current


def is_workspace(folder):
    return all(os.path.isfile(os.path.join(folder, *name.split("/"))) for name in WORKSPACE_FILES)


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise SessionError(EXIT_IO, "cannot read %s: %s" % (display(path), error))


def write_text(path, text):
    try:
        with open(path, "rb") as handle:
            crlf = b"\r\n" in handle.read()
    except OSError:
        crlf = False
    try:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text.replace("\n", "\r\n") if crlf else text)
    except OSError as error:
        raise SessionError(EXIT_IO, "cannot write %s: %s" % (display(path), error))


def one_line(text, what):
    """A text that goes into a cell of the registry: one line, no table bar."""
    if not TEXT.match(text or ""):
        raise SessionError(EXIT_BAD_INPUT, "the %s is one line without a table bar: %r" % (what, text))
    return text.strip()


def words_of(registry_text):
    """The words of the rows, by the language of the column names of the registry."""
    header, _ = status.parse_table(registry_text)
    if not header:
        raise SessionError(EXIT_NOT_WORKSPACE, "the session registry has no table to add a row to")
    return WORDS["ru"] if status.column(header, ("состояние",)) is not None else WORDS["en"]


def is_open(session):
    return session["state"].casefold() in status.OPEN_STATES


def role_notes(folder, tags, instructed):
    """Name the role of this session in every project that has roles; refuse while its side is barred.

    A project that is not registered says nothing. The roles of a project that has them
    are read before anything is written, so that a barred side leaves no row behind.
    """
    notes = []
    for tag in tags:
        try:
            roles = status.role_state(status.resolve_project(folder, tag), os.environ)
        except status.PathOfAnotherSystem as error:
            raise SessionError(EXIT_IO, "the project '%s' cannot be read: %s" % (tag, error))
        except status.ReaderError as error:
            if error.code == status.EXIT_UNREADABLE:
                raise SessionError(EXIT_IO, str(error))
            continue
        if not roles["path"]:
            continue
        if roles["problems"]:
            trouble = "the roles of '%s' have a line that cannot be read: %s" % (tag, "; ".join(roles["problems"]))
            if not instructed:
                raise SessionError(EXIT_BARRED, trouble + "; put the line right, or repeat with --instructed when the work was asked for directly")
            notes.append(trouble)
        if roles["ambiguous"]:
            raise SessionError(EXIT_BARRED, "the side of this session is not known in '%s': %s are both set; name one side per variable" % (tag, " and ".join(roles["ambiguous"])))
        side = roles["side"]
        if not side:
            notes.append("no side of the roles of '%s' names this session" % tag)
            continue
        line = "your role in '%s': %s — %s" % (tag, side["label"], side["role"] or "no role named")
        if roles["barred"]:
            if not instructed:
                raise SessionError(EXIT_BARRED, "this side is barred in '%s' until %s unless the work is asked for directly; repeat with --instructed when it was" % (tag, roles["barred"]))
            line += "; barred now until %s, opened by a direct instruction" % roles["barred"]
        notes.append(line)
    return notes


def fill_journal(template, values):
    """Fill the title and the labelled lines of a journal template, and keep every other line."""
    lines = []
    for line in template.splitlines():
        match = status.FIELD.match(line)
        if match:
            label = status.norm(match.group(1))
            for name, labels in JOURNAL_LINES:
                if label in labels and name in values:
                    line = "- %s: %s" % (match.group(1).strip(), values[name])
                    break
        elif not lines and TITLE.match(line) and "title" in values:
            line = "# " + values["title"]
        lines.append(line)
    return "\n".join(lines) + "\n"


def free_name(folder, name):
    """The name of a journal that is free in a folder, with a number from the second one on."""
    base = "%s-%s" % (time.strftime("%Y-%m-%d"), name)
    candidate, count = base, 1
    while os.path.exists(os.path.join(folder, candidate + ".md")):
        count += 1
        candidate = "%s-%d" % (base, count)
    return candidate


def row_cells(header, values):
    """The cells of a registry row, in the order of the columns of this registry."""
    cells = [""] * len(header)
    for name in COLUMNS:
        index = status.column(header, getattr(status, "SES_" + name.upper()))
        if index is not None and name in values:
            cells[index] = values[name]
    return "| " + " | ".join(cells) + " |"


def updated(text, date):
    """Set the day of the status file, when its first lines name one."""
    lines = text.splitlines()
    for index, line in enumerate(lines[:5]):
        match = UPDATED.match(line)
        if match:
            lines[index] = "%s: %s%s" % (match.group(1), date, match.group(3))
            break
    return "\n".join(lines) + "\n"


def add_active(text, line, date):
    """Put a task first in the section of the active tasks, and drop a line that says that nothing is active."""
    lines, at = text.splitlines(), None
    section = None
    kept = []
    for item in lines:
        if item.startswith("## "):
            section = "active" if ACTIVE_HEADING.match(item) else None
        elif section == "active" and status.NOTHING_ACTIVE.match(item.strip()):
            continue
        kept.append(item)
    for index, item in enumerate(kept):
        if item.startswith("## ") and ACTIVE_HEADING.match(item):
            first = index + 1
            at = first
            while at < len(kept) and not kept[at].strip():
                at += 1
            del kept[first + 1:at]  # one empty line after the heading is enough
            at = min(first + (1 if at > first else 0), len(kept))
            break
    if at is None:
        raise SessionError(EXIT_NOT_WORKSPACE, "STATUS.md has no section of the active tasks")
    kept.insert(at, line)
    if at > 0 and kept[at - 1].strip():  # the heading needs an empty line in front of the task
        kept.insert(at, "")
        at += 1
    if at + 1 < len(kept) and kept[at + 1].startswith("## "):  # and a heading needs one in front of it
        kept.insert(at + 1, "")
    return updated("\n".join(kept) + "\n", date)


def close_in_status(text, journal, result, words, date):
    """Take the line of the active tasks that points at the journal, and put the result first in the section of the last result.

    A line that says that nothing is recorded yet makes way for the result.
    Returns the new text, or None when no line of the active tasks points at the journal, and where the result went.
    """
    lines, found, place = [], None, None
    section = None
    for item in text.splitlines():
        if item.startswith("## "):
            section = "active" if ACTIVE_HEADING.match(item) else "result" if RESULT_HEADING.match(item) else None
        if section == "result" and NOTHING_RECORDED.match(item.strip()):
            continue
        if section == "active" and found is None and "sessions/" + journal in item:
            found = len(lines)
        lines.append(item)
        if item.startswith("## ") and section == "result":
            place = len(lines)
    if found is None:
        return None, "none"
    del lines[found]
    dropped = 1
    if 0 < found < len(lines) and not lines[found - 1].strip() and not lines[found].strip():
        del lines[found]  # the empty lines that framed the task leave one behind
        dropped = 2
    if place is None:
        return updated("\n".join(lines) + "\n", date), "removed"
    place -= dropped if found < place else 0
    end = place
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    kept = lines[place:end]
    while kept and not kept[0].strip():  # one empty line after the heading, in front of the result
        del kept[0]
    lines[place:end] = ["", "%s [%s](sessions/%s)" % (result, words["journal"], journal), ""] + kept
    return updated("\n".join(lines) + "\n", date), "moved"


def start(args):
    """Claim the row of a session; return what was written."""
    folder = workspace_from(args.workspace)
    registry = os.path.join(folder, "sessions", "INDEX.md")
    template_path = os.path.join(folder, "sessions", "TEMPLATE.md")
    state_path = os.path.join(folder, "STATUS.md")
    for path in (template_path, state_path):
        if not os.path.isfile(path):
            raise SessionError(EXIT_NOT_WORKSPACE, "the workspace has no %s" % display(path))
    if not NAME.match(args.name):
        raise SessionError(EXIT_BAD_INPUT, "name '%s' is not valid: lowercase letters, digits and hyphens" % args.name)
    goal = one_line(args.goal, "goal")
    area = one_line(args.area, "area of work") if args.area else ""
    following = one_line(args.next, "next step") if args.next else ""
    tags = [tag.strip() for tag in args.project.split(",") if tag.strip()] if args.project else []
    for tag in tags:
        if not TAG.match(tag):
            raise SessionError(EXIT_BAD_INPUT, "project '%s' is not valid: an id in lowercase letters, digits and hyphens, a component after a slash" % tag)
    roles = role_notes(folder, tags, getattr(args, "instructed", False))

    registry_text = read_text(registry)
    try:
        header, _ = status.parse_table(registry_text)
        sessions = status.parse_sessions(registry_text)
    except status.ReaderError as error:
        raise SessionError(EXIT_NOT_WORKSPACE, "the session registry is not a registry: %s" % error)
    words = words_of(registry_text)
    for session in sessions:  # an open row keeps its name, whatever journal stands beside it
        if is_open(session) and session["session"] == args.name:
            raise SessionError(EXIT_BAD_INPUT, "session '%s' has an open row already; close it first or choose another name" % args.name)
    stem = free_name(os.path.join(folder, "sessions"), args.name)
    name = stem[DATE_LENGTH + 1:]
    for session in sessions:  # a numbered name may be taken by an open row whose journal is gone
        if is_open(session) and session["session"] == name:
            raise SessionError(EXIT_BAD_INPUT, "session '%s' has an open row already; close it first or choose another name" % name)

    date = time.strftime("%Y-%m-%d")
    journal = os.path.join(folder, "sessions", stem + ".md")
    values = {"date": date, "project": ", ".join(tags) or words["outside"], "state": words["open"], "goal": goal, "title": goal}
    if area:
        values["area"] = area
    row = row_cells(header, {
        "date": date, "name": "`%s`" % name, "project": ", ".join("`%s`" % tag for tag in tags) or words["none"],
        "state": words["open"], "result": goal, "next": following or words["none"], "journal": "[%s](%s.md)" % (words["journal"], stem),
    })
    registry_new = workspace.append_row(registry_text, row)
    state_new = add_active(read_text(state_path), "- %s [%s](sessions/%s.md)" % (goal, words["journal"], stem), date)

    write_text(journal, fill_journal(read_text(template_path), values))
    try:
        write_text(registry, registry_new)
        write_text(state_path, state_new)
    except SessionError:
        try:
            os.remove(journal)  # a journal without a row is taken back, so that a second run starts clean
        except OSError:
            pass
        raise
    return {"workspace": folder, "name": name, "journal": journal, "registry": registry, "status": state_path, "roles": roles}


def close(args):
    """Close the row of a session; return what was written and what was left alone."""
    folder = workspace_from(args.workspace)
    registry = os.path.join(folder, "sessions", "INDEX.md")
    state_path = os.path.join(folder, "STATUS.md")
    registry_text = read_text(registry)
    try:
        header, _ = status.parse_table(registry_text)
        sessions = status.parse_sessions(registry_text)
    except status.ReaderError as error:
        raise SessionError(EXIT_NOT_WORKSPACE, "the session registry is not a registry: %s" % error)
    words = words_of(registry_text)
    mine = [session for session in sessions if session["session"] == args.name]
    rows = [session for session in mine if is_open(session)]
    if not rows:
        raise SessionError(EXIT_NO_ROW, "no open row of session '%s' in sessions/INDEX.md%s" % (
            args.name, "" if not mine else "; its row is %s already" % mine[-1]["state"]))
    if len(rows) > 1:
        raise SessionError(EXIT_BAD_INPUT, "%d open rows belong to session '%s'; close all but one by hand" % (len(rows), args.name))
    row = rows[0]
    result = one_line(args.result, "result")
    following = one_line(args.next, "next step")

    lines = registry_text.splitlines()
    cells = [cell.strip() for cell in lines[row["line"] - 1].strip().strip("|").split("|")]
    for name, value in (("state", words["done"]), ("result", result), ("next", following or words["none"])):
        index = status.column(header, getattr(status, "SES_" + name.upper()))
        if index is not None and index < len(cells):
            cells[index] = value
    lines[row["line"] - 1] = "| " + " | ".join(cells) + " |"
    write_text(registry, "\n".join(lines) + "\n")

    notes = []
    journal = os.path.basename(row["journal"]) if row["journal"] else ""
    if journal and os.path.isfile(os.path.join(folder, "sessions", journal)):
        path = os.path.join(folder, "sessions", journal)
        text, count = STATE_LINE.subn(lambda match: match.group(1) + match.group(2) + match.group(3) + words["done"], read_text(path), count=1)
        if count:
            write_text(path, text)
            notes.append("the state line of the journal is set")
        else:
            notes.append("the journal has no state line; set it by hand")
    else:
        notes.append("no journal of this row was found; set its state by hand")

    state_text = read_text(state_path)
    state_new, where = close_in_status(state_text, journal, result, words, time.strftime("%Y-%m-%d"))
    if state_new is None:
        notes.append("no line of the active tasks in STATUS.md points at the journal; update it by hand")
    else:
        write_text(state_path, state_new)
        notes.append("the task is %s" % ("moved to the last result in STATUS.md" if where == "moved" else "taken out of the active tasks of STATUS.md"))
    return {"workspace": folder, "name": args.name, "registry": registry, "notes": notes}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Open and close a working session by the protocol of a workspace.")
    parser.add_argument("--workspace", default="", help="workspace directory (default: the nearest one at or above the current directory)")
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="claim a journal and a row of the session registry")
    begin.add_argument("--name", required=True, help="short name of the session: lowercase letters, digits and hyphens")
    begin.add_argument("--goal", required=True, help="the result that can be checked, in one line")
    begin.add_argument("--project", default="", help="project ids from projects/INDEX.md, separated by commas; a component after a slash")
    begin.add_argument("--area", default="", help="directories and files of the work, in one line")
    begin.add_argument("--next", default="", help="the next step, in one line")
    begin.add_argument("--instructed", action="store_true", help="the work was asked for directly, so a window that bars the side of a project does not hold the row")
    end = commands.add_parser("close", help="close the row of a session")
    end.add_argument("--name", required=True, help="the name given at the start")
    end.add_argument("--result", required=True, help="what was changed or established, in one line")
    end.add_argument("--next", required=True, help="the next step, in one line")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        if args.command == "start":
            made = start(args)
            print("Session: %s" % made["name"])
            print("Journal: %s" % display(made["journal"]))
            print("Row:     open in sessions/INDEX.md")
            print("Status:  added to the active tasks of STATUS.md")
            for note in made["roles"]:
                print("Role:    %s" % note)
            print("Next: write the journal as the work goes; AGENTS.md of the workspace holds its rules.")
        else:
            done = close(args)
            print("Closed:  %s" % done["name"])
            print("Row:     completed in sessions/INDEX.md")
            for note in done["notes"]:
                print("Note:    %s" % note)
            print("Next: record in STATUS.md anything the next session must know.")
    except SessionError as error:
        print("error: %s" % error, file=sys.stderr)
        return error.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
