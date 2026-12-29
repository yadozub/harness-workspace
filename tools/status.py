#!/usr/bin/env python3
"""Resolve the current state of a project, or of the whole workspace, from files alone.

The reader is called from a shell and needs nothing but the Python standard library::

    python -I tools/status.py --workspace <dir> --project <id> [--json]
    python -I tools/status.py --workspace <dir> [--json]

With ``--project`` it follows the read path of docs/architecture.md:

1. the project registry ``projects/INDEX.md`` gives the card of the project;
2. the card designates the local status document;
3. that document is read from the project's own directory;
4. the session registry ``sessions/INDEX.md`` gives the latest handoffs;
5. the roles file of the project, when it has one — ``ROLES.md`` in its directory, or
   the file its card names under ``Roles`` — states what each side does in it; the
   side whose variable is set in this session is named, with a window that bars it now;
6. ``SETUP.md`` of the workspace states the environment: its section for the project,
   and the containers of the machine when a line ``engine:`` names one that answers.

Without ``--project`` it returns the state of the workspace itself: the active
tasks section of ``STATUS.md``, the Markdown files waiting in ``incoming/``
and the open sessions of the session registry, then the whole setup file. A
workspace without that folder has nothing waiting. The folder's ``README.md``
is its note, not material.

Columns, card fields and the active tasks heading are found by their labels,
in the original wording of the workspace and in English. A cell counts as a
path when it ends in a file extension. A relative path is resolved against the
project directory, and a relative project directory against the workspace
directory, with either separator. A path that is absolute only on another
system — a drive letter where none name the roots, a root without a drive
where they do — is named and not read.

Exit codes:
    0  resolved
    3  the workspace or its project registry is missing or unreadable
    4  the project id is unknown
    5  a capability is missing: no card, no designated status document,
       a project group asked without a component, no session registry,
       a path of another system
    6  a designated file cannot be read
"""

import argparse
import json
import os
import re
import shlex
import subprocess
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
CARD_ROLES = ("роли", "roles")
ROLES_FILE = "ROLES.md"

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
DRIVE = re.compile(r"^[A-Za-z]:[\\/]")  # a path that starts absolute on a system with drive letters
SEPARATOR = re.compile(r":?-{3,}:?")

# the roles file of a project: a heading names a side by a variable, lines under it say its role and window
SIDE = re.compile(r"^##\s+(.+?)\s+[—–-]\s+([A-Z][A-Z0-9_]+)\s*$")
NOTES_HEADING = re.compile(r"^##\s+(.+?)\s*$")
ROLE_LINE = re.compile(r"^[-*]\s+(?:role|роль)\s*:\s*(.*)$", re.IGNORECASE)
WINDOW_LINE = re.compile(r"^[-*]\s+(?:window|окно)\s*:\s*(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})\s*$", re.IGNORECASE)
WINDOW_KEY = re.compile(r"^[-*]\s+(?:window|окно)\s*:", re.IGNORECASE)
LIST_MARKER = re.compile(r"^[-*]\s+")

INCOMING_LIMIT = 5
INCOMING_NOTE = "readme.md"
SETUP_FILE = "SETUP.md"
SETUP_LIMIT = 40
CONTAINER_LIMIT = 30
ENGINE_TIMEOUT = 5  # seconds the container engine has to answer
ENGINE_ARGUMENTS = ("ps", "-a", "--format", "{{.Names}}\t{{.Status}}\t{{.Ports}}")
ENGINE_LINE = re.compile(r"^[-*]\s+(?:engine|движок)\s*:\s*(.+?)\s*$", re.IGNORECASE)
ENGINE_DOWN = re.compile(r"cannot connect|error during connect|daemon|not running|the system cannot find", re.IGNORECASE)
CONTAINER_WORDS = {
    "missing": "no container engine on PATH",
    "down": "the engine is installed but not running",
    "silent": "the engine did not answer in %d seconds",
    "not run": "the engine could not be run",
    "error": "the engine answered with an error",
}


class ReaderError(Exception):
    """An explicit failure; ``code`` is the process exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def norm(label):
    return label.strip().strip("`").casefold()


def display(path):
    return os.path.normpath(path).replace(os.sep, "/")


class PathOfAnotherSystem(ReaderError):
    """A path that is absolute only on another system."""


def elsewhere(path):
    """Whether a path is absolute on another system and not on this one: a drive letter, a root or a
    server share where none of them name the roots here."""
    if os.path.sep == "\\":
        return path.startswith("/") and not path.startswith("//")  # a root with neither a drive nor a server
    return bool(DRIVE.match(path)) or path.startswith("\\")  # a drive letter, a root or a server without a root here


def resolve(path, base):
    """A path of the registry or of a card: as it is when it is absolute here, else below ``base``; either separator."""
    if elsewhere(path):
        raise PathOfAnotherSystem(EXIT_CAPABILITY, "a path of another system, not read here: %s; name it by a relative path" % path)
    return path if os.path.isabs(path) else os.path.join(base, path.replace("\\", "/"))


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


def parse_roles(text):
    """Return the sides, the notes and the problems of a roles file.

    A heading ``## <label> — <VARIABLE>`` names a side. Under it, ``role`` says what the
    side does and ``window`` a span of the local clock, ``HH:MM-HH:MM``, inside which the
    side is barred; a span may cross midnight, and one that ends where it starts is the
    whole day. Any other heading starts a section whose lines are notes. A window line
    that is not such a span is a problem, named with its line: it is never dropped.
    """
    sides, notes, problems, side = [], [], [], None
    for number, line in enumerate(text.splitlines(), start=1):
        match = SIDE.match(line)
        if match:
            side = {"label": match.group(1).strip(), "variable": match.group(2), "role": "", "window": None}
            sides.append(side)
            continue
        if line.startswith("#"):
            side = None
            continue
        content = line.strip()
        if not content:
            continue
        if side is not None:
            role = ROLE_LINE.match(content)
            if role:
                side["role"] = role.group(1).strip()
                continue
            if WINDOW_KEY.match(content):
                window = WINDOW_LINE.match(content)
                if window and all(int(part) < limit for part, limit in zip(window.groups(), (24, 60, 24, 60))):
                    side["window"] = tuple(int(part) for part in window.groups())
                else:
                    problems.append("line %d is not a window of the form HH:MM-HH:MM: %s" % (number, content))
                continue
        notes.append(LIST_MARKER.sub("", content))
    return {"sides": sides, "notes": notes, "problems": problems}


def barred(side, now):
    """Return the end of the window of a side when the given time lies inside it, else None."""
    window = side.get("window")
    if not window:
        return None
    start, end = window[0] * 60 + window[1], window[2] * 60 + window[3]
    clock = now.hour * 60 + now.minute
    inside = clock >= start or clock < end if start > end else start <= clock < end
    return "%02d:%02d" % (window[2], window[3]) if inside or start == end else None


def role_state(project, environ, now=None):
    """What the roles file of a project says, and which of its sides this session is.

    A side is known when exactly one of the listed variables is set; when more than one
    is, the side is not known and the variables are named.
    """
    state = {"path": project.get("roles"), "sides": [], "notes": [], "problems": [], "side": None, "barred": None, "ambiguous": []}
    if not state["path"]:
        return state
    parsed = parse_roles(read_text(state["path"]))
    state["sides"], state["notes"], state["problems"] = parsed["sides"], parsed["notes"], parsed["problems"]
    named = [side for side in parsed["sides"] if environ.get(side["variable"])]
    if len(named) == 1:
        state["side"] = named[0]
        state["barred"] = barred(named[0], now or datetime.now())
    elif named:
        state["ambiguous"] = [side["variable"] for side in named]
    return state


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
    roles = field(fields, CARD_ROLES)
    if not roles and os.path.isfile(os.path.join(directory, ROLES_FILE)):
        roles = ROLES_FILE
    return {
        "id": identifier,
        "name": name,
        "card": display(card_path),
        "local_directory": display(directory),
        "entry_point": display(resolve(entry, directory)) if entry else None,
        "status_document": display(resolve(status, directory)),
        "components": list(components),
        "roles": display(resolve(roles, directory)) if roles else None,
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


def parse_setup(text):
    """Split the setup file into its sections: a name and the lines under it.

    Text before the first heading of the second level is a section without a name.
    """
    sections = []
    for line in text.splitlines():
        heading = NOTES_HEADING.match(line)
        if heading:
            sections.append({"name": heading.group(1).strip(), "lines": []})
        elif line.strip() and not line.startswith("#"):
            if not sections:
                sections.append({"name": "", "lines": []})
            sections[-1]["lines"].append(line.rstrip())
    return sections


def setup_state(workspace, identifier=None, full=False):
    """What the setup file of the workspace states, for the whole workspace or for one project.

    Never raises: a file that cannot be read comes back with an error in the result, so that a
    summary built from it still reaches a session. ``engine`` is the command the file names on
    a line ``engine:``, or None when it names none.
    """
    result = {"path": None, "lines": [], "text": "", "total_lines": 0, "shown_lines": 0, "truncated": False, "error": None, "engine": None}
    path = os.path.join(workspace, SETUP_FILE)
    if not os.path.exists(path):
        return result
    result["path"] = display(path)
    try:
        sections = parse_setup(read_text(path))
    except ReaderError as error:
        result["error"] = str(error)
        return result
    for section in sections:
        for line in section["lines"]:
            found = ENGINE_LINE.match(line)
            if found and not result["engine"]:
                result["engine"] = found.group(1)
    names = {identifier} if identifier else None
    if identifier and "/" in identifier:
        names.add(identifier.split("/")[0])
    chosen = [section for section in sections if names is None or section["name"] in names]
    lines = []
    for section in chosen:
        lines += ["## " + section["name"]] if section["name"] else []
        lines += section["lines"]
    shown = lines if full else lines[:SETUP_LIMIT]
    result.update(lines=shown, text="\n".join(shown), total_lines=len(lines), shown_lines=len(shown), truncated=len(shown) < len(lines))
    return result


def engine_run(command, timeout):
    """Run the container engine and return its exit code, its output and its error output."""
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return done.returncode, done.stdout, done.stderr


def container_state(engine, timeout=ENGINE_TIMEOUT, run=None):
    """The containers of the machine as the engine lists them, or the reason it does not.

    ``run`` takes the command and the timeout and returns the exit code, the output and the
    error output; it raises FileNotFoundError for a missing engine and TimeoutExpired for one
    that does not answer. A test passes its own, so that no real engine is called.
    """
    state = {"engine": engine, "state": "listed", "items": [], "stopped": 0, "omitted": 0, "detail": "", "seconds": timeout}
    try:
        command = shlex.split(engine) + list(ENGINE_ARGUMENTS)
    except ValueError:
        state.update(state="error", detail="the engine line cannot be read: %s" % engine)
        return state
    try:
        code, out, err = (run or engine_run)(command, timeout)
    except FileNotFoundError:
        state["state"] = "missing"
        return state
    except subprocess.TimeoutExpired:
        state["state"] = "silent"
        return state
    except (OSError, ValueError) as error:  # a path that cannot be run, a command that cannot be built
        state.update(state="not run", detail="%s: %s" % (type(error).__name__, error))
        return state
    if code != 0:
        state["state"] = "down" if ENGINE_DOWN.search(err or "") else "error"
        state["detail"] = next((line.strip() for line in (err or "").splitlines() if line.strip()), "")
        return state
    items = []
    for line in out.splitlines():
        if line.strip():
            parts = line.split("\t")
            items.append((parts + ["", ""])[:3] if len(parts) > 1 else [line.strip(), "", ""])
    running = [item for item in items if item[1].strip().lower().startswith("up")]
    state["items"] = running[:CONTAINER_LIMIT]
    state["stopped"] = len(items) - len(running)
    state["omitted"] = max(len(running) - CONTAINER_LIMIT, 0)
    return state


def setup_lines(setup):
    """The lines that show the setup file, or none when there is nothing to show."""
    if not setup or not setup["path"] or setup["error"] or not setup["total_lines"]:
        return []
    lines = ["Setup:    %s (%d lines)" % (setup["path"], setup["total_lines"])]
    lines += ["  " + line for line in setup["lines"]]
    if setup["truncated"]:
        lines.append("  ... %d of %d lines shown; use --full" % (setup["shown_lines"], setup["total_lines"]))
    return lines


def container_lines(containers):
    """The lines that show the containers of the machine, or why the engine did not list them."""
    if not containers:
        return []
    if containers["state"] != "listed":
        words = CONTAINER_WORDS[containers["state"]]
        line = "Containers: " + (words % containers["seconds"] if containers["state"] == "silent" else words)
        return [line + (": %s" % containers["detail"] if containers["detail"] else "")]
    lines = ["Containers: %d running, %d stopped" % (len(containers["items"]) + containers["omitted"], containers["stopped"])]
    for name, status, ports in containers["items"]:
        lines.append("  " + "  ".join(part for part in (name, status, ports) if part))
    if containers["omitted"]:
        lines.append("  ... and %d more running" % containers["omitted"])
    return lines


def environment_lines(result):
    """The setup and the containers of a result as lines, for the reader and for the reminder."""
    setup = result.get("setup")
    head = ["Setup:    cannot be read: %s" % setup["error"]] if setup and setup["error"] else setup_lines(setup)
    return head + container_lines(result.get("containers"))


def collect(args):
    workspace = os.path.abspath(args.workspace)
    project = resolve_project(workspace, args.project)
    warnings = []
    for key, label in (("local_directory", "local directory"), ("entry_point", "entry point")):
        if project[key] and not os.path.exists(project[key]):
            warnings.append("%s of '%s' does not exist: %s" % (label, project["id"], project[key]))

    roles = None
    try:
        roles = role_state(project, os.environ)
    except ReaderError as error:
        warnings.append(str(error))
    if roles:
        warnings.extend("roles of '%s': %s" % (project["id"], problem) for problem in roles["problems"])

    setup = setup_state(workspace, project["id"], getattr(args, "full", False))
    containers = container_state(setup["engine"]) if setup["engine"] else None

    lines = read_text(project["status_document"]).splitlines()
    shown = lines if args.full else lines[: max(args.lines, 0)]
    result = {
        "workspace": display(workspace),
        "project": project,
        "roles": roles,
        "setup": setup,
        "containers": containers,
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
    setup = setup_state(workspace, None, getattr(args, "full", False))
    return {
        "workspace": display(workspace),
        "status": display(path),
        "status_modified": stamp(path),
        "active_tasks": tasks,
        "incoming": incoming(workspace),
        "open_sessions": newest_first([s for s in load_sessions(workspace) if s["open"]]),
        "setup": setup,
        "containers": container_state(setup["engine"]) if setup["engine"] else None,
    }


def print_sessions(sessions):
    for session in unique(sessions):
        print()
        print("%s  %s  %s  %s" % ("OPEN " if session["open"] else "     ", session["date"], session["session"], session["state"]))
        print("    Result:  %s" % session["result"])
        print("    Next:    %s" % session["next"])
        print("    Journal: %s" % (session["journal"] or "not linked"))


def print_roles(roles):
    print("Roles:    %s" % roles["path"])
    for side in roles["sides"]:
        line = "  %s (%s): %s" % (side["label"], side["variable"], side["role"] or "no role named")
        if side["window"]:
            line += "; barred %02d:%02d-%02d:%02d unless instructed directly" % side["window"]
        print(line)
    for note in roles["notes"]:
        print("  - %s" % note)
    for problem in roles["problems"]:
        print("  ! %s" % problem)
    side = roles["side"]
    if roles["ambiguous"]:
        print("Your side: not known, more than one listed variable is set: %s" % ", ".join(roles["ambiguous"]))
        return
    if not side:
        print("Your side: none of the listed variables is set in this session")
        return
    line = "Your side: %s — %s" % (side["label"], side["role"] or "no role named")
    if roles["barred"]:
        line += "; barred now until %s unless instructed directly" % roles["barred"]
    print(line)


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
        extra = environment_lines(result)
        if extra:
            print()
            print("\n".join(extra))
        return
    project, status, sessions = result["project"], result["status"], result["sessions"]
    print("Project:  %s (%s)" % (project["id"], project["name"]))
    print("Card:     %s" % project["card"])
    print("Directory: %s" % project["local_directory"])
    print("Entry:    %s" % (project["entry_point"] or "not designated"))
    print("Status:   %s (%d lines, modified %s)" % (status["path"], status["total_lines"], status["modified"]))
    if result.get("roles") and result["roles"]["path"]:
        print_roles(result["roles"])
    extra = environment_lines(result)
    if extra:
        print("\n".join(extra))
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
