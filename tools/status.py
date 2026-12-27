#!/usr/bin/env python3
"""Resolve the current state of a project, or of the whole workspace, from files alone.

The reader is called from a shell and needs nothing but the Python standard library::

    python -I tools/status.py --workspace <dir> --project <id> [--json]
    python -I tools/status.py --workspace <dir> [--json]

With ``--project`` it follows the read path of docs/architecture.md:

1. the project registry ``projects/INDEX.md`` gives the card of the project;
2. the card designates the local status document;
3. that document is read from the project's own directory;
4. the session registry ``sessions/INDEX.md`` gives the latest handoffs.

Without ``--project`` it returns the state of the workspace itself: the active
tasks section of ``STATUS.md``, the Markdown files waiting in ``incoming/``
and the open sessions of the session registry. A workspace without that folder
has nothing waiting. The folder's ``README.md`` is its note, not material.

Columns, card fields and the active tasks heading are found by their labels,
in the original wording of the workspace and in English. A cell counts as a
path when it ends in a file extension. A relative path is resolved against the
project directory, and a relative project directory against the workspace
directory.

Exit codes:
    0  resolved
    3  the workspace or its project registry is missing or unreadable
    4  the project id is unknown
    5  a capability is missing: no card, no designated status document,
       a project group asked without a component, no session registry
    6  a designated file cannot be read
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime

EXIT_WORKSPACE = 3
EXIT_UNKNOWN_PROJECT = 4
EXIT_CAPABILITY = 5
EXIT_UNREADABLE = 6

REG_ID = ("id",)
REG_NAME = ("проект", "project", "name")
REG_DIR = ("локальный каталог", "local directory")
REG_CARD = ("карточка", "card")
REG_ENTRY = ("обязательная точка входа", "required entry point", "entry point")
REG_STATUS = ("локальный статус", "local status")

CARD_DIR = ("локальный каталог", "local directory")
CARD_STATUS = ("локальный статусный документ", "local status document")

SES_DATE = ("дата", "date")
SES_NAME = ("сессия", "session")
SES_PROJECT = ("проект / компонент", "project / component", "project")
SES_STATE = ("состояние", "state", "status")
SES_RESULT = ("результат или точка остановки", "result or stop point", "result")
SES_NEXT = ("следующий шаг", "next step")
SES_JOURNAL = ("журнал / источник", "journal / source", "journal")

ACTIVE_HEADING = re.compile(r"^##\s+(активные задачи|active tasks)\s*$", re.IGNORECASE)

OPEN_STATES = (
    "в работе",
    "ожидает пользователя",
    "заблокирована",
    "in progress",
    "waiting for user",
    "blocked",
)

FIELD = re.compile(r"^-\s+([^:`]+):\s*(.*)$")
COMPONENT = re.compile(r"^-\s+`([^`]+/[^`]+)`\s*[—–-]\s*`([^`]+)`")
COMPONENTS_HEADING = re.compile(r"^##\s+(компоненты|components)\s*$", re.IGNORECASE)
NOTHING_ACTIVE = re.compile(r"^[-*]\s*(?:nothing is active|no active tasks|ничего нет|активных задач нет|открытых задач нет|нет активных задач)\s*[.!]?\s*$", re.IGNORECASE)
LINK = re.compile(r"\]\(([^)]+)\)")
SPAN = re.compile(r"^`([^`]+)`$")
EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")
SEPARATOR = re.compile(r":?-{3,}:?")

INCOMING_LIMIT = 5
INCOMING_NOTE = "readme.md"


class ReaderError(Exception):
    """An explicit failure; ``code`` is the process exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def norm(label):
    return label.strip().strip("`").casefold()


def display(path):
    return os.path.normpath(path).replace(os.sep, "/")


def resolve(path, base):
    return path if os.path.isabs(path) else os.path.join(base, path)


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError as error:
        raise ReaderError(EXIT_UNREADABLE, "cannot read %s: %s" % (display(path), error.strerror or error))
    except UnicodeDecodeError:
        raise ReaderError(EXIT_UNREADABLE, "cannot read %s: not UTF-8 text" % display(path))


def stamp(path):
    try:
        return datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return "unknown"


def parse_table(text):
    """Return the header cells and the data rows of the first Markdown table.

    Each row comes with the number of its line in the file, so that an error can name it.
    """
    header, rows = None, []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.lstrip().startswith("|"):
            if rows:
                break
            continue
        row = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if header is None:
            header = row
        elif not all(SEPARATOR.fullmatch(cell) for cell in row):
            rows.append((number, row))
    return header or [], rows


def column(header, labels):
    for index, cell in enumerate(header):
        if norm(cell) in labels:
            return index
    return None


def pick(row, index):
    return row[index] if index is not None and index < len(row) else ""


def is_path(cell):
    return bool(EXTENSION.search(cell))


def code(cell):
    """Return the content of a cell that consists of one code span, else the cell text."""
    match = SPAN.match(cell.strip())
    return match.group(1).strip() if match else cell.strip()


def link(cell):
    match = LINK.search(cell)
    return match.group(1).strip() if match else None


def field(fields, labels):
    """Return the card field under the first of its labels that is present."""
    for label in labels:
        if label in fields:
            return code(fields[label])
    return ""


def parse_registry(text):
    header, rows = parse_table(text)
    columns = {
        "id": column(header, REG_ID),
        "name": column(header, REG_NAME),
        "dir": column(header, REG_DIR),
        "card": column(header, REG_CARD),
        "entry": column(header, REG_ENTRY),
        "status": column(header, REG_STATUS),
    }
    if columns["id"] is None or columns["card"] is None:
        raise ReaderError(EXIT_WORKSPACE, "project registry needs 'ID' and 'Card' columns; found: %s" % (", ".join(header) or "none"))
    projects = {}
    for number, row in rows:
        if len(row) != len(header):
            raise ReaderError(EXIT_WORKSPACE, "project registry line %d has %d cells, expected %d" % (number, len(row), len(header)))
        identifier = code(pick(row, columns["id"]))
        if not identifier:
            raise ReaderError(EXIT_WORKSPACE, "project registry line %d has no ID" % number)
        status = code(pick(row, columns["status"]))
        entry = code(pick(row, columns["entry"]))
        projects[identifier] = {
            "id": identifier,
            "name": pick(row, columns["name"]),
            "directory": code(pick(row, columns["dir"])),
            "card": link(pick(row, columns["card"])),
            "entry_point": entry if is_path(entry) else None,
            "status_document": status if is_path(status) else None,
        }
    return projects


def parse_card(text):
    """Return the labelled fields and the components of a project card."""
    fields, components = {}, {}
    for line in text.splitlines():
        match = COMPONENT.match(line)
        if match:
            components[match.group(1).strip()] = match.group(2).strip()
            continue
        match = FIELD.match(line)
        if match:
            fields.setdefault(norm(match.group(1)), match.group(2).strip())
    return fields, components


def declares_group(text):
    """Tell whether a project card has a section for components, as the kit writes for a group."""
    return any(COMPONENTS_HEADING.match(line) for line in text.splitlines())


def load_card(workspace, row):
    if not row["card"]:
        raise ReaderError(EXIT_CAPABILITY, "project '%s' has no card in the registry" % row["id"])
    path = resolve(row["card"], os.path.join(workspace, "projects"))
    text = read_text(path)
    return path, parse_card(text) + (declares_group(text),)


def resolve_project(workspace, identifier):
    registry = os.path.join(workspace, "projects", "INDEX.md")
    if not os.path.isfile(registry):
        raise ReaderError(EXIT_WORKSPACE, "no project registry at %s; --workspace must point to the workspace directory" % display(registry))
    projects = parse_registry(read_text(registry))

    group = identifier.split("/")[0]
    direct = identifier in projects
    if not direct and not ("/" in identifier and group in projects):
        raise ReaderError(EXIT_UNKNOWN_PROJECT, "unknown project '%s'; registered: %s" % (identifier, ", ".join(projects) or "none"))
    row = projects[identifier if direct else group]

    card_path, (fields, components, declared) = load_card(workspace, row)
    directory = field(fields, CARD_DIR) or row["directory"]
    if not directory:
        raise ReaderError(EXIT_CAPABILITY, "project '%s' designates no local directory" % row["id"])
    directory = resolve(directory, workspace)

    if direct:
        status = field(fields, CARD_STATUS)
        if not is_path(status):
            status = row["status_document"] or ""
        name = row["name"]
    else:
        if identifier not in components:
            raise ReaderError(EXIT_UNKNOWN_PROJECT, "component '%s' is not listed in the card of '%s'; listed: %s" % (identifier, group, ", ".join(components) or "none"))
        status = components[identifier]
        name = "%s / %s" % (row["name"], identifier.split("/", 1)[1])
    if not is_path(status):
        if components or declared:
            raise ReaderError(EXIT_CAPABILITY, "project '%s' is a group with no single status document; request a component: %s" % (identifier, ", ".join(components) or "none yet"))
        raise ReaderError(EXIT_CAPABILITY, "project '%s' designates no local status document" % identifier)

    entry = row["entry_point"]
    return {
        "id": identifier,
        "name": name,
        "card": display(card_path),
        "local_directory": display(directory),
        "entry_point": display(resolve(entry, directory)) if entry else None,
        "status_document": display(resolve(status, directory)),
        "components": list(components),
    }


def parse_sessions(text):
    header, rows = parse_table(text)
    columns = {
        "date": column(header, SES_DATE),
        "name": column(header, SES_NAME),
        "project": column(header, SES_PROJECT),
        "state": column(header, SES_STATE),
        "result": column(header, SES_RESULT),
        "next": column(header, SES_NEXT),
        "journal": column(header, SES_JOURNAL),
    }
    if columns["project"] is None or columns["state"] is None:
        raise ReaderError(EXIT_CAPABILITY, "session registry needs 'Project / component' and 'State' columns; found: %s" % (", ".join(header) or "none"))
    sessions = []
    for number, row in rows:
        if len(row) != len(header):
            raise ReaderError(EXIT_CAPABILITY, "session registry line %d has %d cells, expected %d" % (number, len(row), len(header)))
        sessions.append({
            "line": number,
            "date": code(pick(row, columns["date"])),
            "session": code(pick(row, columns["name"])),
            "tags": [code(part) for part in pick(row, columns["project"]).split(",")],
            "state": code(pick(row, columns["state"])),
            "result": pick(row, columns["result"]),
            "next": pick(row, columns["next"]),
            "journal": link(pick(row, columns["journal"])),
        })
    return sessions


def relevant(session, identifier):
    if identifier in session["tags"]:
        return True
    group = identifier.split("/")[0]
    return "/" in identifier and group in session["tags"]


def load_sessions(workspace):
    """Return every session row of the workspace, with its journal path resolved."""
    registry = os.path.join(workspace, "sessions", "INDEX.md")
    if not os.path.isfile(registry):
        raise ReaderError(EXIT_CAPABILITY, "no session registry at %s" % display(registry))
    sessions = parse_sessions(read_text(registry))
    for session in sessions:
        session["open"] = session["state"].casefold() in OPEN_STATES
        session["journal"] = display(resolve(session["journal"], os.path.join(workspace, "sessions"))) if session["journal"] else None
    return sessions


def unique(sessions):
    """Drop a session listed twice, keeping the order."""
    seen, kept = set(), []
    for session in sessions:
        if session["line"] not in seen:
            seen.add(session["line"])
            kept.append(session)
    return kept


def newest_first(sessions):
    sessions = list(sessions)
    sessions.reverse()
    return sessions


def handoffs(workspace, identifier, limit):
    matching = newest_first([s for s in load_sessions(workspace) if relevant(s, identifier)])
    return {
        "matching": len(matching),
        "open": [s for s in matching if s["open"]],
        "latest": matching[: max(limit, 0)],
    }


def active_tasks(text):
    """Return the lines of the active tasks section of the workspace status, without the line of a template that says that nothing is active."""
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = bool(ACTIVE_HEADING.match(line))
            continue
        if inside and line.strip() and not NOTHING_ACTIVE.match(line.strip()):
            lines.append(line.rstrip())
    return lines


def collect(args):
    workspace = os.path.abspath(args.workspace)
    project = resolve_project(workspace, args.project)
    warnings = []
    for key, label in (("local_directory", "local directory"), ("entry_point", "entry point")):
        if project[key] and not os.path.exists(project[key]):
            warnings.append("%s of '%s' does not exist: %s" % (label, project["id"], project[key]))

    lines = read_text(project["status_document"]).splitlines()
    shown = lines if args.full else lines[: max(args.lines, 0)]
    result = {
        "workspace": display(workspace),
        "project": project,
        "status": {
            "path": project["status_document"],
            "modified": stamp(project["status_document"]),
            "total_lines": len(lines),
            "shown_lines": len(shown),
            "truncated": len(shown) < len(lines),
            "text": "\n".join(shown),
        },
        "sessions": None,
        "warnings": warnings,
    }
    try:
        result["sessions"] = handoffs(workspace, project["id"], args.sessions)
    except ReaderError:
        if not args.json:
            emit(result, args)
        raise
    for session in unique(result["sessions"]["open"] + result["sessions"]["latest"]):
        if session["journal"] and not os.path.exists(session["journal"]):
            warning = "journal of '%s' does not exist: %s" % (session["session"], session["journal"])
            if warning not in warnings:
                warnings.append(warning)
    return result


def incoming(workspace):
    """Return the waiting Markdown files, with their names cut to a fixed limit."""
    folder = os.path.join(workspace, "incoming")
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        names = []
    except OSError as error:
        raise ReaderError(EXIT_UNREADABLE, "cannot read %s: %s" % (display(folder), error.strerror or error))
    waiting = sorted(
        name for name in names
        if name.casefold().endswith(".md")
        and name.casefold() != INCOMING_NOTE
        and os.path.isfile(os.path.join(folder, name))
    )
    return {
        "count": len(waiting),
        "files": waiting[:INCOMING_LIMIT],
        "omitted": max(len(waiting) - INCOMING_LIMIT, 0),
    }


def summarize(args):
    workspace = os.path.abspath(args.workspace)
    path = os.path.join(workspace, "STATUS.md")
    if not os.path.isfile(path):
        raise ReaderError(EXIT_UNREADABLE, "no workspace status at %s" % display(path))
    tasks = active_tasks(read_text(path))
    return {
        "workspace": display(workspace),
        "status": display(path),
        "status_modified": stamp(path),
        "active_tasks": tasks,
        "incoming": incoming(workspace),
        "open_sessions": newest_first([s for s in load_sessions(workspace) if s["open"]]),
    }


def print_sessions(sessions):
    for session in unique(sessions):
        print()
        print("%s  %s  %s  %s" % ("OPEN " if session["open"] else "     ", session["date"], session["session"], session["state"]))
        print("    Result:  %s" % session["result"])
        print("    Next:    %s" % session["next"])
        print("    Journal: %s" % (session["journal"] or "not linked"))


def emit(result, args):
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print("Workspace: %s" % result["workspace"])
    if "project" not in result:
        print("Status:    %s (modified %s)" % (result["status"], result["status_modified"]))
        print()
        print("Active tasks: %s" % (len(result["active_tasks"])))
        for line in result["active_tasks"]:
            print("  " + line)
        print()
        print("Incoming material: %d file(s) waiting" % result["incoming"]["count"])
        for name in result["incoming"]["files"]:
            print("  " + name)
        if result["incoming"]["omitted"]:
            print("  ... and %d more" % result["incoming"]["omitted"])
        print()
        print("Open sessions: %d" % len(result["open_sessions"]))
        print_sessions(result["open_sessions"])
        return
    project, status, sessions = result["project"], result["status"], result["sessions"]
    print("Project:  %s (%s)" % (project["id"], project["name"]))
    print("Card:     %s" % project["card"])
    print("Directory: %s" % project["local_directory"])
    print("Entry:    %s" % (project["entry_point"] or "not designated"))
    print("Status:   %s (%d lines, modified %s)" % (status["path"], status["total_lines"], status["modified"]))
    print()
    print(status["text"])
    if status["truncated"]:
        print("... %d of %d lines shown; use --lines or --full" % (status["shown_lines"], status["total_lines"]))
    if sessions is None:
        return
    print()
    print("Sessions: %d registry rows match '%s', %d open" % (sessions["matching"], project["id"], len(sessions["open"])))
    print_sessions(sessions["open"] + sessions["latest"])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Resolve the current state of a project, or of the whole workspace, from a Harness Workspace.")
    parser.add_argument("--workspace", default=".", help="workspace directory (default: current directory)")
    parser.add_argument("--project", help="project id, or group/component for a project group; omit for the workspace state")
    parser.add_argument("--json", action="store_true", help="print one JSON document")
    parser.add_argument("--sessions", type=int, default=3, help="latest matching handoffs to show (default: 3)")
    parser.add_argument("--lines", type=int, default=40, help="status document lines to show (default: 40)")
    parser.add_argument("--full", action="store_true", help="show the whole status document")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    try:
        result = collect(args) if args.project else summarize(args)
    except ReaderError as error:
        if args.json:
            print(json.dumps({"error": {"code": error.code, "message": str(error)}}, ensure_ascii=False))
        else:
            print("error: %s" % error, file=sys.stderr)
        return error.code
    emit(result, args)
    for warning in result.get("warnings", []):
        print("warning: %s" % warning, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
