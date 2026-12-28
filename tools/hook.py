#!/usr/bin/env python3
"""Remind a session of the workspace protocol, without ever blocking it.

The script is called by a lifecycle hook, prints one JSON document for the
harness and always exits with code 0: also when the workspace is unreadable,
when the status reader is missing and when its own arguments are wrong.

    python -I tools/hook.py start  [--workspace <dir>] [--session <id>]
    python -I tools/hook.py prompt [--workspace <dir>] [--session <id>]
    python -I tools/hook.py stop   [--workspace <dir>] [--session <id>]

``--session -`` serves a harness that passes the event as a JSON document on
standard input instead of variables: the script then reads the session
identifier, and the directory of the session (``cwd``), from that document.

``start`` (SessionStart) injects the state of the workspace: the active tasks,
the incoming material, the open sessions, the setup of the workspace and the
containers of the machine, as the status reader resolves them. It runs on every
start of a session, also after a resume or a compaction, and keeps the first
start time of the session.

``stop`` (Stop) notes which rows of the session registry are open and had
their journal change while the turn ran: since the last prompt of the session,
or since its start, and not later than the moment the turn ended. It prints
nothing. A harness may drop the text a hook prints at stop, so the reminder is
not delivered there.

``prompt`` (UserPromptSubmit) delivers the reminder: when an earlier turn of
the session changed the journal of a row that is still open, the next prompt
of the session is told which rows, once. A row closed in the meantime is left
out. A session that only chats, or that registered nothing, is left alone.
The reminder never blocks.

Each run appends one line to ``<workspace>/hooks/log.jsonl``. The session
identifier comes from ``--session`` or from the environment variable a harness
injects; only a short hash of it is stored. One marker per session holds its
first start time, the time of its last prompt and the rows that wait for a
reminder. A run changes the marker under a lock and writes it whole or not at
all. A reminder is printed only after its delivery is recorded, and is put
back when it cannot be printed. ``HOOK_LOCK_WAIT`` sets for how many seconds a
run waits for the lock, two by default; the tests shorten it. A marker of a
session that did not start for MARKER_DAYS days is removed.

The directory of the session comes from the variable a harness injects
(``ZCODE_PROJECT_DIR`` or ``CLAUDE_PROJECT_DIR``), else from the event document
on standard input (``--session -``), else from the working directory. Without
``--workspace`` the script serves the nearest workspace: the directory of the
session, or the closest one above it, that holds ``STATUS.md``,
``sessions/INDEX.md`` and ``projects/INDEX.md``. With ``--workspace`` it acts
only in a session whose directory is that workspace or lies inside it. In any
other session the script ends at once and writes nothing.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

EVENT_NAMES = {"start": "SessionStart", "prompt": "UserPromptSubmit", "stop": "Stop"}
SESSION_VARIABLES = ("CLAUDE_SESSION_ID", "ZCODE_SESSION_ID")
PROJECT_VARIABLES = ("ZCODE_PROJECT_DIR", "CLAUDE_PROJECT_DIR")
MARKER_DAYS = 30
LOCK_STALE = 10  # seconds: a lock held longer than this was left behind by a run that died
SKEW = 2  # seconds: how far ahead of the clock a journal may be stamped and still count as changed
WORKSPACE_FILES = ("STATUS.md", "sessions/INDEX.md", "projects/INDEX.md")  # what tells that a folder is a workspace
try:
    LOCK_WAIT = float(os.environ.get("HOOK_LOCK_WAIT", 2))
except ValueError:
    LOCK_WAIT = 2.0


def project_directory(stated=""):
    """Return the directory of the calling session and the name of where it was found."""
    for name in PROJECT_VARIABLES:
        value = os.environ.get(name, "")
        if value and not value.startswith("${"):
            return value, name
    if stated:
        return stated, "stdin:cwd"
    return os.getcwd(), "cwd"


def event_document():
    """Return the event document a harness passes on standard input, or an empty one."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        text = sys.stdin.buffer.read().decode("utf-8", "replace")
        document = json.loads(text) if text.strip() else {}
        return document if isinstance(document, dict) else {}
    except Exception:
        return {}


def inside(directory, workspace):
    """Tell whether a directory is the workspace or lies inside it."""
    directory = os.path.normcase(os.path.abspath(directory))
    workspace = os.path.normcase(os.path.abspath(workspace))
    return directory == workspace or directory.startswith(workspace.rstrip(os.sep) + os.sep)


def key(session_id):
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:12]


def workspace_above(directory):
    """Return the nearest workspace at or above a directory, or None when there is none."""
    current = os.path.abspath(directory)
    while True:
        if all(os.path.isfile(os.path.join(current, *name.split("/"))) for name in WORKSPACE_FILES):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def state_dir(workspace):
    return os.path.join(workspace, "hooks")


def marker_path(workspace, session_id):
    return os.path.join(state_dir(workspace), key(session_id) + ".json")


def log(workspace, event, record):
    """Append one line to the hook log. A failure to log is ignored."""
    try:
        os.makedirs(state_dir(workspace), exist_ok=True)
        session_id = record.pop("session", "")
        record = dict(record, time=time.strftime("%Y-%m-%dT%H:%M:%S"), event=event, session=key(session_id) if session_id else None)
        with open(os.path.join(state_dir(workspace), "log.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def read_marker(path):
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
        return state if isinstance(state, dict) else None
    except Exception:
        return None


def write_marker(path, state):
    """Write the marker of a session whole or not at all, and tell whether it was written."""
    temporary = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(temporary, path)
        return True
    except Exception:
        try:
            os.remove(temporary)
        except OSError:
            pass
        return False


@contextmanager
def locked(path):
    """Hold the lock of a marker for a change; yield False when another run keeps it."""
    lock = path + ".lock"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError:
        pass
    deadline = time.time() + LOCK_WAIT
    held = False
    while not held:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            held = True
        except FileExistsError:
            if time.time() >= deadline:
                break
            try:
                if time.time() - os.path.getmtime(lock) > LOCK_STALE:
                    os.remove(lock)
                    continue
            except OSError:
                pass
            time.sleep(0.02)
        except OSError:  # no lock can be made here: the change goes on without one
            break
    try:
        yield held
    finally:
        if held:
            try:
                os.remove(lock)
            except OSError:
                pass


def prune(workspace):
    """Remove the markers of sessions that did not start for MARKER_DAYS days, and old locks."""
    cutoff = time.time() - MARKER_DAYS * 86400
    try:
        names = os.listdir(state_dir(workspace))
    except OSError:
        return
    for name in names:
        path = os.path.join(state_dir(workspace), name)
        try:
            if name.endswith(".json") and os.path.getmtime(path) < cutoff:
                os.remove(path)
            elif name.endswith((".lock", ".tmp")) and os.path.getmtime(path) < time.time() - LOCK_STALE:
                os.remove(path)
        except OSError:
            pass


def remember(path):
    """Write the marker of a session and keep its first start time."""
    previous = read_marker(path) or {}
    now = time.time()
    started = previous.get("started")
    if not isinstance(started, (int, float)):
        started = now
    state = {name: previous[name] for name in ("prompted", "pending") if name in previous}
    state["started"] = min(started, now)
    write_marker(path, state)


def answer(event, text):
    return json.dumps({"hookSpecificOutput": {"hookEventName": EVENT_NAMES[event], "additionalContext": text}}, ensure_ascii=False)


def start_text(summary):
    lines = ["Workspace state at session start, resolved from %s:" % summary["status"], ""]
    lines.append("Active tasks: %d" % len(summary["active_tasks"]))
    lines += ["  " + line for line in summary["active_tasks"]]
    lines.append("")
    lines.append("Incoming material: %d file(s) waiting" % summary["incoming"]["count"])
    lines += ["  " + name for name in summary["incoming"]["files"]]
    if summary["incoming"]["omitted"]:
        lines.append("  ... and %d more" % summary["incoming"]["omitted"])
    lines.append("")
    lines.append("Open sessions: %d" % len(summary["open_sessions"]))
    lines += ["  %s  %s  %s" % (s["date"], s["session"], s["state"]) for s in summary["open_sessions"]]
    lines.append("")
    if summary.get("environment"):
        lines += summary["environment"]
        lines.append("")
    lines.append("Follow the protocol in AGENTS.md: claim a line in the session registry before editing shared files, and close it at the end.")
    return "\n".join(lines)


def reminder_text(rows):
    return (
        "%d row(s) of the session registry are open, and the journal of each changed while a turn of this session ran: %s. "
        "If one of them is yours and the work is finished, close it: update your journal and your line in sessions/INDEX.md, then STATUS.md. "
        "Leave the rows of other sessions alone. If your work continues, do nothing." % (len(rows), ", ".join(rows))
    )


def touched_rows(summary, since, until):
    """Return the open session rows whose journal changed between two moments."""
    touched = []
    for session in summary["open_sessions"]:
        try:
            modified = os.path.getmtime(session["journal"]) if session["journal"] else 0
        except OSError:
            modified = 0
        if since <= modified <= until:
            touched.append(session["session"])
    return touched


def summarize(workspace):
    """Build the workspace summary with the status reader that sits next to this script.

    The reader is imported here, not at the top of the file, so that a missing
    or broken reader is one more error the hook reports and survives.
    """
    import status  # noqa: E402

    summary = status.summarize(argparse.Namespace(workspace=workspace))
    summary["environment"] = status.environment_lines(summary)
    return summary


def still_open(workspace, rows):
    """Drop the rows that were closed while the reminder waited for its prompt."""
    try:
        return [session["session"] for session in summarize(workspace)["open_sessions"] if session["session"] in rows]
    except Exception:
        return rows


def give_back(path, rows):
    """Return a reminder to the marker of the session when it could not be printed."""
    with locked(path) as held:
        if held:
            state = read_marker(path) or {}
            state["pending"] = sorted(set(state.get("pending") or []) | set(rows))
            write_marker(path, state)


def start(workspace, session_id, source):
    try:
        summary = summarize(workspace)
    except Exception as error:
        log(workspace, "start", {"session": session_id, "project": source, "ok": False, "error": str(error)[:200]})
        return
    if session_id:
        path = marker_path(workspace, session_id)
        with locked(path) as held:
            if held:
                remember(path)
        prune(workspace)
    log(workspace, "start", {"session": session_id, "project": source, "ok": True, "active_tasks": len(summary["active_tasks"]), "open_sessions": len(summary["open_sessions"])})
    print(answer("start", start_text(summary)))


def stop(workspace, session_id, source):
    """Note the open rows whose journal changed while the turn ran, for the reminder at the next prompt."""
    path = marker_path(workspace, session_id)
    if not session_id or not read_marker(path):
        log(workspace, "stop", {"session": session_id, "project": source, "reason": "no start in this session"})
        return
    ended = time.time()
    try:
        summary = summarize(workspace)
    except Exception as error:
        log(workspace, "stop", {"session": session_id, "project": source, "ok": False, "error": str(error)[:200]})
        return
    with locked(path) as held:  # the reader ran outside the lock: it is slow, and the change is short
        state = read_marker(path) or {}
        since = state.get("prompted") or state.get("started", 0)
        touched = touched_rows(summary, since, ended + SKEW)
        waiting = state.get("pending") if isinstance(state.get("pending"), list) else []
        state["pending"] = sorted(set(waiting) | set(touched))
        saved = write_marker(path, state) if held else False
    log(workspace, "stop", {"session": session_id, "project": source, "rows": len(touched), "pending": len(state["pending"]), "saved": saved})


def prompt(workspace, session_id, source):
    """Remind, once, at the first prompt after a turn of the session changed an open row."""
    path = marker_path(workspace, session_id)
    with locked(path) as held:
        state = read_marker(path) if session_id else None
        if not state:
            log(workspace, "prompt", {"session": session_id, "project": source, "reason": "no start in this session"})
            return
        pending = state.pop("pending", [])
        if not isinstance(pending, list):
            pending = []
        state["prompted"] = time.time()
        saved = write_marker(path, state) if held else False
    if not saved:  # the rows stay in the marker: the reminder waits for a prompt that can record its delivery
        log(workspace, "prompt", {"session": session_id, "project": source, "saved": False})
        return
    delivered = [row for row in still_open(workspace, pending)]
    log(workspace, "prompt", {"session": session_id, "project": source, "rows": len(pending), "delivered": len(delivered)})
    if delivered:
        try:
            print(answer("prompt", reminder_text(delivered)))
        except Exception:  # nothing reached the harness: the reminder comes back
            give_back(path, delivered)


EVENTS = {"prompt": prompt, "start": start, "stop": stop}


class QuietParser(argparse.ArgumentParser):
    """A wrong argument or a help request ends the run with code 0 and no output at all."""

    def error(self, message):
        raise SystemExit(2)

    def print_help(self, file=None):
        pass


def main(argv=None):
    parser = QuietParser(description="Remind a session of the workspace protocol; never blocks.")
    parser.add_argument("event", choices=("prompt", "start", "stop"))
    parser.add_argument("--workspace", default="", help="workspace directory; without it the nearest workspace above the session is served")
    parser.add_argument("--session", help="session identifier (default: the variable a harness injects)")
    try:
        args = parser.parse_args(argv)
    except SystemExit:  # a wrong argument or a help request: nothing to remind about
        return 0
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    session_id = args.session or ""
    stated = ""
    if session_id == "-":  # the event document on standard input describes the session
        document = event_document()
        session_id = str(document.get("session_id") or "")
        stated = str(document.get("cwd") or "")
    if not session_id:
        session_id = next((os.environ[name] for name in SESSION_VARIABLES if os.environ.get(name)), "")
    if session_id.startswith("${"):
        session_id = ""
    project, source = project_directory(stated)
    if args.workspace:  # a session of another workspace: nothing to remind, nothing to log
        workspace = os.path.abspath(args.workspace)
        if not inside(project, workspace):
            return 0
    else:
        workspace = workspace_above(project)
        if workspace is None:
            return 0
    try:
        EVENTS[args.event](workspace, session_id, source)
    except Exception as error:  # a hook must never break a session
        try:
            log(workspace, args.event, {"session": session_id, "project": source, "ok": False, "error": type(error).__name__})
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
