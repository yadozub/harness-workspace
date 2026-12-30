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
"Places" filled in: its tool of this repository and the new workspace. Next to
them the launcher of the reminder is written, ``.agents/hooks/hook.py``, which
the rule of a hook in a harness names: it runs the hook of this repository
by a path that stays while the repository moves. A later run writes the
lines that hold a place again, so that a workspace or a repository which moved
is named by its new paths; every other line of these files stays as it is,
and so does a line that was changed by hand.

With ``--like <workspace>`` the rules come from a workspace that exists: its
``AGENTS.md``, its two templates and its ``decisions/`` are copied, so that a
new workspace starts under a known protocol. ``STATUS.md`` and the registries
are new either way.

``add-project`` registers one project: it writes the card of the project from
the card template of the workspace, with its labelled lines filled in, and
appends one row to ``projects/INDEX.md``. Nothing of the project is changed,
unless ``--init-status`` is given and the project has no status document: then
a stub is written.

Two more forms serve a folder of independent parts. With ``--group`` the
project is registered as a project group: no status document is asked for, the
row says that the status is per component, and the card gets a section for
components. With an id of the form ``group/component`` one line is added to
that section, the component with its status document, in the form the reader
reads. The group must be registered already.

Exit codes:
    0  done
    3  the folder is not a workspace, or a template is missing
    4  the id is not valid, the project is registered, a name would break
       the registry, the group of a component is not registered, the
       component is listed already, or its directory, entry point or status
       document is missing or is not a file
    5  the project, or the component, designates no status document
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
PLACE = re.compile(r"READER_PATH|TOOL_PATH|WORKSPACE_PATH|HOOK_PATH")  # a place of a skill or of the launcher that init fills in
LAUNCHER = os.path.join(".agents", "hooks", "hook.py")  # the launcher of the reminder, which the rule of a hook names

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
RULES = "AGENTS.md"
COMPONENT_STATUS_NAMES = STATUS_NAMES + (RULES,)  # of a part of a group the rules file is the last resort
# what is written for a group, in the language of the registry of the workspace
GROUP_WORDS = {
    "en": {
        "row": "Per component, see the card",
        "card": "per component, see the section below",
        "type": "group of components",
        "heading": "## Components",
        "none": "None yet; one is added with add-project <group>/<component>.",
    },
    "ru": {
        "row": "По компонентам, см. карточку",
        "card": "по компонентам, см. раздел ниже",
        "type": "группа компонентов",
        "heading": "## Компоненты",
        "none": "Пока нет; компонент добавляется командой add-project <группа>/<компонент>.",
    },
}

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
    """A skill of the repository: its template, and the template with its places filled in."""
    name, placeholder, tool = skill
    template = read_text(os.path.join(ROOT, "skills", name, "SKILL.md"))
    filled = template.replace(placeholder, display(os.path.join(ROOT, "tools", tool))).replace("WORKSPACE_PATH", display(workspace))
    return template, filled


def launcher_text():
    """The launcher of the reminder: its template, and the template with the place of the hook filled in."""
    template = read_text(os.path.join(TEMPLATES, "hooks", "hook.py"))
    return template, template.replace("HOOK_PATH", display(os.path.join(ROOT, "tools", "hook.py")))


def follows(line, model):
    """Whether a line of a file still runs like the line of its template, with its places filled in.

    A place between backticks may hold a space. A place inside a command may not, so that a flag
    added by hand next to it is seen as a change and the line is kept.
    """
    pieces = PLACE.split(model)
    pattern = "^"
    for index, piece in enumerate(pieces[:-1]):
        room = "[^`\\n]+" if piece.endswith("`") or pieces[index + 1].startswith("`") else "\\S+"
        pattern += re.escape(piece) + "(%s)" % room
    return re.match(pattern + re.escape(pieces[-1]) + "$", line) is not None


def placed_again(path, template, filled):
    """The text of a file that is already in a workspace with its places written again; ``None`` when nothing changes.

    A line of the file that runs like a line of the template holding a place takes that line as the kit
    writes it now, so that a workspace or a repository which moved is named by its new paths. Every
    other line stays, and so does a line a person changed.
    """
    lines = read_text(path).split("\n")
    changed = False
    for model, line in zip(template.split("\n"), filled.split("\n")):
        if not PLACE.search(model):
            continue
        for index, current in enumerate(lines):
            if follows(current, model):
                changed = changed or current != line
                lines[index] = line
                break
    return "\n".join(lines) if changed else None


def put_placed(path, template, filled, created, kept, updated):
    """Write a file whose places the kit fills, a skill or the launcher: a new file, or the places of one that is already there."""
    if not os.path.exists(path):
        write_text(path, filled)
        created.append(display(path))
        return
    text = placed_again(path, template, filled)
    if text is None:
        kept.append(display(path))
    else:
        write_text(path, text, crlf=windows_ends(path))
        updated.append(display(path))


def init(args):
    """Make a workspace in a folder; return the files that were written, those that were left alone and those whose places changed."""
    workspace = os.path.abspath(args.directory)
    like = os.path.abspath(args.like) if args.like else ""
    if like and not os.path.isfile(os.path.join(like, "AGENTS.md")):
        raise KitError(EXIT_NOT_WORKSPACE, "not a workspace, it has no AGENTS.md: %s" % display(like))
    created, kept, updated = [], [], []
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
        template, filled = skill_text(workspace, skill)
        put_placed(os.path.join(workspace, ".agents", "skills", skill[0], "SKILL.md"), template, filled, created, kept, updated)
    template, filled = launcher_text()
    put_placed(os.path.join(workspace, *LAUNCHER.split("/")), template, filled, created, kept, updated)
    return created, kept, updated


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


def language(text):
    """The words of a registry, by the language of the name of its column of projects."""
    header, _ = status.parse_table(text)
    return "ru" if status.column(header, ("проект",)) is not None else "en"


def group_card(card, words):
    """Return the card of a group: the filled template, and a section for its components at the end."""
    return card.rstrip("\n") + "\n\n" + words["heading"] + "\n\n" + words["none"] + "\n"


def with_component(card, identifier, stored, words):
    """Return the card of a group with one line for a component, after the last line of a component."""
    line = "- `%s` — `%s`" % (identifier, stored)
    lines = card.splitlines()
    listed = [index for index, item in enumerate(lines) if status.COMPONENT.match(item)]
    if listed:
        lines.insert(listed[-1] + 1, line)
        return "\n".join(lines) + "\n"
    heading = next((index for index, item in enumerate(lines) if status.COMPONENTS_HEADING.match(item)), None)
    if heading is None:  # the card has no section for components yet: one is added at the end
        while lines and not lines[-1].strip():
            del lines[-1]
        lines += ["", words["heading"], ""]
        heading = len(lines) - 2
    place = heading + 1
    while place < len(lines) and not lines[place].strip():
        place += 1
    if place < len(lines) and lines[place] == words["none"]:
        lines[place] = line  # the line that said that there is none yet gives way to the first
    else:
        lines.insert(place, line)
    return "\n".join(lines) + "\n"


def take_back(made):
    """Remove the files a failed run wrote, so that a second run starts clean."""
    for path in made:
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass


def add_component(args, workspace, registry, text, projects):
    """Add one component to the card of a registered group; return what was written."""
    group, _, component = args.id.partition("/")
    if not ID.match(component) or not ID.match(group):
        raise KitError(EXIT_BAD_PROJECT, "component '%s' is not valid: group/component, each in lowercase letters, digits and hyphens" % args.id)
    if group not in projects:
        raise KitError(EXIT_BAD_PROJECT, "group '%s' is not registered; registered: %s" % (group, ", ".join(projects) or "none"))
    row = projects[group]
    if not row["card"]:
        raise KitError(EXIT_BAD_PROJECT, "group '%s' has no card in the registry" % group)
    card_path = status.resolve(row["card"], os.path.join(workspace, "projects"))
    if not os.path.isfile(card_path):
        raise KitError(EXIT_BAD_PROJECT, "the card of the group does not exist: %s" % display(card_path))
    card = read_text(card_path)
    fields, listed = status.parse_card(card)
    if args.id in listed:
        raise KitError(EXIT_BAD_PROJECT, "component '%s' is listed already in the card of '%s'" % (args.id, group))
    base = status.field(fields, status.CARD_DIR) or row["directory"]  # the reader resolves the status document against it
    if not base:
        raise KitError(EXIT_BAD_PROJECT, "group '%s' designates no local directory" % group)
    directory = os.path.abspath(args.directory)
    if not os.path.isdir(directory):
        raise KitError(EXIT_BAD_PROJECT, "the directory of the component does not exist: %s" % display(directory))

    wanted = args.status or next((name for name in COMPONENT_STATUS_NAMES if os.path.isfile(os.path.join(directory, name))), "")
    stub = None
    if not (wanted and os.path.isfile(os.path.join(directory, wanted))):
        if not args.init_status:
            raise KitError(
                EXIT_NO_STATUS if not wanted else EXIT_BAD_PROJECT,
                "the component has no status document and no rules file; pass --status <file>, or --init-status to write a stub"
                if not wanted
                else "the status document of the component does not exist: %s; pass --init-status to write it"
                % display(os.path.join(directory, wanted)),
            )
        wanted = wanted or STATUS_NAMES[0]
        stub = os.path.join(directory, wanted)
    cell(wanted, "status document")
    stored = stored_directory(status.resolve(base, workspace), os.path.join(directory, wanted))
    updated = with_component(card, args.id, stored, GROUP_WORDS[language(text)])

    made = []
    try:
        if stub:
            if os.path.isdir(stub):
                raise KitError(EXIT_BAD_PROJECT, "the status document of the component is a folder, not a file: %s" % display(stub))
            made.append(stub)
            write_text(stub, STATUS_STUB % (args.id, time.strftime("%Y-%m-%d")))
        write_text(card_path, updated, crlf=windows_ends(card_path))
    except KitError:
        take_back(made)
        raise
    return {"workspace": workspace, "group": group, "card": card_path, "stub": stub, "status": os.path.join(directory, wanted), "line": stored}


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
    words = GROUP_WORDS[language(text)]
    if "/" in args.id:
        if args.group:
            raise KitError(EXIT_BAD_PROJECT, "--group is for a group; '%s' names a component" % args.id)
        return add_component(args, workspace, registry, text, projects)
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
    args.type = args.type or (words["type"] if args.group else "project")
    cell(args.type, "type of the project")
    if entry:
        cell(entry, "entry point")

    wanted, stub = "", None
    if not args.group:  # a group has no status document of its own: each component has one
        wanted = args.status or next((name for name in STATUS_NAMES if os.path.isfile(os.path.join(directory, name))), "")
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
        "status": words["card"] if args.group else wanted,
        "type": args.type,
        "registered": today,
        "checked": today,
    }
    template = os.path.join(workspace, "projects", "TEMPLATE.md")
    template = read_text(template) if os.path.isfile(template) else read_text(os.path.join(TEMPLATES, "projects", "TEMPLATE.md"))
    card = fill_card(template, values)
    if args.group:
        card = group_card(card, words)
    row = "| `%s` | %s | `%s` | [Card](%s.md) | %s | %s |" % (
        args.id, args.name, stored, args.id, "`%s`" % entry if entry else "not designated", wanted or words["row"])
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
        write_text(card_path, card)
        write_text(registry, updated, crlf=windows_ends(registry))
    except KitError:
        take_back(made)
        raise
    return {
        "workspace": workspace,
        "card": card_path,
        "registry": registry,
        "stub": stub,
        "entry": entry,
        "status": os.path.join(directory, wanted) if wanted else "",
        "group": args.group,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create a workspace from this repository, and register projects in it.")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("init", help="make a workspace in a folder")
    new.add_argument("directory")
    new.add_argument("--like", default="", help="a workspace whose rules, templates and decisions are copied")
    add = commands.add_parser("add-project", help="register a project, a project group or a component of a group in a workspace")
    add.add_argument("id", help="the id of the project; group/component for a component of a registered group")
    add.add_argument("--directory", required=True, help="the folder of the project, or of the component")
    add.add_argument("--workspace", default=".", help="workspace directory (default: current directory)")
    add.add_argument("--name", default="", help="name of the project (default: the id)")
    add.add_argument("--entry", default="", help="the file a session reads first, relative to the project (default: AGENTS.md when it exists)")
    add.add_argument("--status", default="", help="the status document of the project, relative to the project (default: STATUS.md, else NEXT_STEP.md; for a component else AGENTS.md)")
    add.add_argument("--init-status", action="store_true", help="write a stub status document when the project, or the component, has none")
    add.add_argument("--type", default="", help="type of the project, for its card (default: project, or group of components with --group)")
    add.add_argument("--group", action="store_true", help="register a project group: its parts are registered as group/component")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        if args.command == "init":
            created, kept, updated = init(args)
            print("Workspace: %s" % display(os.path.abspath(args.directory)))
            print("Created: %d" % len(created))
            for path in created:
                print("  " + path)
            print("Kept, a file was already there: %d" % len(kept))
            for path in kept:
                print("  " + path)
            print("Updated, a place changed: %d" % len(updated))
            for path in updated:
                print("  " + path)
            print("Next: open the folder in a harness, then register a project with add-project.")
        else:
            args.name = args.name or args.id
            written = add_project(args)
            if "line" in written:
                print("Component '%s' added to the card of '%s' in %s" % (args.id, written["group"], display(written["workspace"])))
            else:
                print("Registered '%s' in %s" % (args.id, display(written["workspace"])))
            print("Card:    %s" % display(written["card"]))
            if "line" in written:
                print("Status:  %s%s" % (display(written["status"]), " (a stub was written)" if written["stub"] else ""))
                print("Line:    `%s`" % written["line"])
                print("Next: ask for the component as %s; the entry point is the one of the group." % args.id)
            else:
                print("Entry:   %s" % (written["entry"] or "not designated"))
                print("Status:  %s%s" % (display(written["status"]) if written["status"] else "per component, in the card", " (a stub was written)" if written["stub"] else ""))
                if written["group"]:
                    print("Next: register each part with add-project %s/<component> --directory <dir>." % args.id)
                else:
                    print("Next: describe the project in its card, and its current task in the status document.")
    except KitError as error:
        print("error: %s" % error, file=sys.stderr)
        return error.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
