#!/usr/bin/env python3
"""Create a workspace from this repository, and register projects in it.

The standard library only::

    python -I tools/workspace.py init <dir> [--like <workspace>]
    python -I tools/workspace.py add-project <id> --directory <dir> [--workspace <dir>] [options]

``init`` makes a new workspace in ``<dir>``: the rules of the protocol
(``AGENTS.md``), ``STATUS.md``, the registries, the two templates, the
decision folder and ``incoming/README.md``. Each file comes from ``templates/`` of this repository and is
written only where no file stands yet, so that a second run changes nothing.
The skills of the status reader and of the session are installed in
``.agents/skills/`` of the new workspace, each with the two lines under
"Places" filled in: its tool of this repository and the new workspace.

With ``--like <workspace>`` the rules come from a workspace that exists: its
``AGENTS.md``, its two templates and its ``decisions/`` are copied, so that a
new workspace starts under a known protocol. ``STATUS.md`` and the registries
are new either way.

``add-project`` registers one project: it writes the card of the project from
the card template of the workspace, with its labelled lines filled in, and
appends one row to ``projects/INDEX.md``. Nothing of the project is changed,
unless ``--init-status`` is given and the project has no status document: then
a stub is written.

Exit codes:
    0  done
    3  the folder is not a workspace, or a template is missing
    4  the id is not valid, the project is registered, a name would break
       the registry, or its directory, entry point or status document is
       missing or is not a file
    5  the project designates no status document
    6  a file cannot be read or written
"""

import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import status  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(ROOT, "templates")
# the skills init installs: the folder of each, the placeholder it carries for its tool, and that tool
SKILLS = (
    ("status-reader", "READER_PATH", "status.py"),
    ("workspace-session", "TOOL_PATH", "session.py"),
)

EXIT_NOT_WORKSPACE = 3
EXIT_BAD_PROJECT = 4
EXIT_NO_STATUS = 5
EXIT_IO = 6

ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
CELL = re.compile(r"^[^|`\r\n]+$")  # what may go into a cell of the registry, or into a line of the card
FIELD = re.compile(r"^-\s+([^:`]+):\s*(.*)$")
DATE = "<YYYY-MM-DD>"

# what init writes, relative to the workspace
SKELETON = (
    "AGENTS.md",
    "STATUS.md",
    "sessions/INDEX.md",
    "sessions/TEMPLATE.md",
    "knowledge/INDEX.md",
    "projects/INDEX.md",
    "projects/TEMPLATE.md",
    "decisions/README.md",
    "incoming/README.md",
)
# taken from the workspace given with --like, and not from the templates
INHERITED = ("AGENTS.md", "sessions/TEMPLATE.md", "projects/TEMPLATE.md")

# the lines of a card that add-project fills, by the labels the reader knows
CARD_LINES = (
    ("id", ("id",)),
    ("directory", ("local directory", "локальный каталог")),
    ("status", ("local status document", "локальный статусный документ")),
    ("type", ("type", "тип")),
    ("registered", ("registered", "дата регистрации")),
    ("checked", ("links checked", "дата проверки ссылок")),
)
STATUS_NAMES = ("STATUS.md", "NEXT_STEP.md")  # the first one found is designated

STATUS_STUB = """# %s

## Active tasks

- Nothing is active.

## Last result

The project was registered in the workspace on %s.

## Next step

Describe the current task here.
"""


class KitError(Exception):
    """An explicit failure; ``code`` is the process exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def display(path):
    return os.path.normpath(path).replace(os.sep, "/")


def parts(relative):
    return relative.split("/")


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise KitError(EXIT_IO, "cannot read %s: %s" % (display(path), error))


def write_text(path, text, crlf=False):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text.replace("\n", "\r\n") if crlf else text)
    except OSError as error:
        raise KitError(EXIT_IO, "cannot write %s: %s" % (display(path), error))


def put(path, text, created, kept):
    """Write a file that does not exist yet, and say which of the two it was."""
    if os.path.exists(path):
        kept.append(display(path))
        return
    write_text(path, text)
    created.append(display(path))


def skill_text(workspace, skill):
    """A skill of the repository with its two places filled in."""
    name, placeholder, tool = skill
    text = read_text(os.path.join(ROOT, "skills", name, "SKILL.md"))
    return text.replace(placeholder, display(os.path.join(ROOT, "tools", tool))).replace("WORKSPACE_PATH", display(workspace))


def init(args):
    """Make a workspace in a folder; return the files that were written and those that were left alone."""
    workspace = os.path.abspath(args.directory)
    like = os.path.abspath(args.like) if args.like else ""
    if like and not os.path.isfile(os.path.join(like, "AGENTS.md")):
        raise KitError(EXIT_NOT_WORKSPACE, "not a workspace, it has no AGENTS.md: %s" % display(like))
    created, kept = [], []
    for relative in SKELETON:
        if like and relative in INHERITED:
            text = read_text(os.path.join(like, *parts(relative)))
        else:
            text = read_text(os.path.join(TEMPLATES, *parts(relative))).replace(DATE, time.strftime("%Y-%m-%d"))
        put(os.path.join(workspace, *parts(relative)), text, created, kept)
    if like and os.path.isdir(os.path.join(like, "decisions")):
        for name in sorted(os.listdir(os.path.join(like, "decisions"))):
            path = os.path.join(like, "decisions", name)
            if os.path.isfile(path):
                put(os.path.join(workspace, "decisions", name), read_text(path), created, kept)
    for skill in SKILLS:
        put(os.path.join(workspace, ".agents", "skills", skill[0], "SKILL.md"), skill_text(workspace, skill), created, kept)
    return created, kept


def fill_card(template, values):
    """Fill the labelled lines of a card template and keep every other line."""
    lines = []
    for line in template.splitlines():
        match = FIELD.match(line)
        if match:
            label = status.norm(match.group(1))
            for name, labels in CARD_LINES:
                if label in labels and name in values:
                    line = "- %s: %s" % (match.group(1).strip(), values[name])
                    break
        lines.append(line)
    return "\n".join(lines) + "\n"


def append_row(text, row):
    """Return the registry with one row after the last row of its first table, or None when it has no table."""
    lines, last = text.splitlines(), None
    for index, line in enumerate(lines):
        if line.lstrip().startswith("|"):
            last = index
        elif last is not None:
            break
    if last is None:
        return None
    lines.insert(last + 1, row)
    return "\n".join(lines) + "\n"


def stored_directory(workspace, directory):
    """The path of a project as the registry keeps it: relative from inside the workspace, absolute from outside."""
    base, place = os.path.normcase(workspace).rstrip(os.sep) + os.sep, os.path.normcase(directory)
    inside = place == os.path.normcase(workspace) or place.startswith(base)
    return display(os.path.relpath(directory, workspace)) if inside else display(directory)


def windows_ends(path):
    """Tell whether a text file ends its lines with CRLF."""
    try:
        with open(path, "rb") as handle:
            return b"\r\n" in handle.read()
    except OSError:
        return False


def cell(text, what):
    """A value that goes into a cell of the registry, or into a line of the card: one line, no table bar, no backtick."""
    if not CELL.match(text):
        raise KitError(EXIT_BAD_PROJECT, "the %s may not contain a table bar, a backtick or a line break: %r" % (what, text))
    return text


def add_project(args):
    """Register one project; return what was written."""
    workspace = os.path.abspath(args.workspace)
    registry = os.path.join(workspace, "projects", "INDEX.md")
    if not os.path.isfile(registry):
        raise KitError(EXIT_NOT_WORKSPACE, "no project registry at %s; run init first, or pass --workspace" % display(registry))
    text = read_text(registry)
    try:
        projects = status.parse_registry(text)
    except status.ReaderError as error:
        raise KitError(EXIT_NOT_WORKSPACE, "the project registry is not a registry: %s" % error)
    if not ID.match(args.id):
        raise KitError(EXIT_BAD_PROJECT, "id '%s' is not valid: lowercase letters, digits and hyphens" % args.id)
    if args.id in projects:
        raise KitError(EXIT_BAD_PROJECT, "project '%s' is registered already" % args.id)
    card_path = os.path.join(workspace, "projects", args.id + ".md")
    if os.path.exists(card_path):
        raise KitError(EXIT_BAD_PROJECT, "a file with the name of the card exists: %s" % display(card_path))
    directory = os.path.abspath(args.directory)
    if not os.path.isdir(directory):
        raise KitError(EXIT_BAD_PROJECT, "the directory of the project does not exist: %s" % display(directory))

    entry = args.entry or ("AGENTS.md" if os.path.isfile(os.path.join(directory, "AGENTS.md")) else "")
    if entry and not os.path.isfile(os.path.join(directory, entry)):
        raise KitError(EXIT_BAD_PROJECT, "the entry point of the project does not exist: %s" % display(os.path.join(directory, entry)))
    cell(args.name, "name of the project")
    cell(args.type, "type of the project")
    if entry:
        cell(entry, "entry point")

    wanted = args.status or next((name for name in STATUS_NAMES if os.path.isfile(os.path.join(directory, name))), "")
    stub = None
    if not (wanted and os.path.isfile(os.path.join(directory, wanted))):
        if not args.init_status:
            raise KitError(
                EXIT_NO_STATUS if not wanted else EXIT_BAD_PROJECT,
                "the project has no status document; pass --status <file>, or --init-status to write a stub"
                if not wanted
                else "the status document of the project does not exist: %s; pass --init-status to write it"
                % display(os.path.join(directory, wanted)),
            )
        wanted = wanted or STATUS_NAMES[0]
        stub = os.path.join(directory, wanted)
    cell(wanted, "status document")

    stored = stored_directory(workspace, directory)
    today = time.strftime("%Y-%m-%d")
    values = {
        "id": "`%s`" % args.id,
        "directory": "`%s`" % stored,
        "status": wanted,
        "type": args.type,
        "registered": today,
        "checked": today,
    }
    template = os.path.join(workspace, "projects", "TEMPLATE.md")
    template = read_text(template) if os.path.isfile(template) else read_text(os.path.join(TEMPLATES, "projects", "TEMPLATE.md"))
    row = "| `%s` | %s | `%s` | [Card](%s.md) | %s | %s |" % (
        args.id, args.name, stored, args.id, "`%s`" % entry if entry else "not designated", wanted)
    updated = append_row(text, row)
    if updated is None:
        raise KitError(EXIT_NOT_WORKSPACE, "the project registry has no table to add a row to")

    made = []
    try:
        if stub:  # the stub comes first: a project must not be left registered without a status document
            if os.path.isdir(stub):
                raise KitError(EXIT_BAD_PROJECT, "the status document of the project is a folder, not a file: %s" % display(stub))
            made.append(stub)
            write_text(stub, STATUS_STUB % (args.name, today))
        made.append(card_path)
        write_text(card_path, fill_card(template, values))
        write_text(registry, updated, crlf=windows_ends(registry))
    except KitError:
        for path in made:  # a file this run wrote is taken back, so that a second run starts clean
            if os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        raise
    return {
        "workspace": workspace,
        "card": card_path,
        "registry": registry,
        "stub": stub,
        "entry": entry,
        "status": os.path.join(directory, wanted),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create a workspace from this repository, and register projects in it.")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("init", help="make a workspace in a folder")
    new.add_argument("directory")
    new.add_argument("--like", default="", help="a workspace whose rules, templates and decisions are copied")
    add = commands.add_parser("add-project", help="register a project in a workspace")
    add.add_argument("id")
    add.add_argument("--directory", required=True, help="the folder of the project")
    add.add_argument("--workspace", default=".", help="workspace directory (default: current directory)")
    add.add_argument("--name", default="", help="name of the project (default: the id)")
    add.add_argument("--entry", default="", help="the file a session reads first, relative to the project (default: AGENTS.md when it exists)")
    add.add_argument("--status", default="", help="the status document of the project, relative to the project (default: STATUS.md, else NEXT_STEP.md)")
    add.add_argument("--init-status", action="store_true", help="write a stub status document when the project has none")
    add.add_argument("--type", default="project", help="type of the project, for its card (default: project)")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        if args.command == "init":
            created, kept = init(args)
            print("Workspace: %s" % display(os.path.abspath(args.directory)))
            print("Created: %d" % len(created))
            for path in created:
                print("  " + path)
            print("Kept, a file was already there: %d" % len(kept))
            for path in kept:
                print("  " + path)
            print("Next: open the folder in a harness, then register a project with add-project.")
        else:
            args.name = args.name or args.id
            written = add_project(args)
            print("Registered '%s' in %s" % (args.id, display(written["workspace"])))
            print("Card:    %s" % display(written["card"]))
            print("Entry:   %s" % (written["entry"] or "not designated"))
            print("Status:  %s%s" % (display(written["status"]), " (a stub was written)" if written["stub"] else ""))
            print("Next: describe the project in its card, and its current task in the status document.")
    except KitError as error:
        print("error: %s" % error, file=sys.stderr)
        return error.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
