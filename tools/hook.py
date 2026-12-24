#!/usr/bin/env python3
"""Remind a session of the workspace protocol, without ever blocking it.

The script is called by a lifecycle hook, prints one JSON document for the
harness and always exits with code 0: also when the workspace is unreadable,
when the status reader is missing and when its own arguments are wrong.

    python -I tools/hook.py start --workspace <dir> [--session <id>]
    python -I tools/hook.py stop  --workspace <dir> [--session <id>]

``--session -`` serves a harness that passes the event as a JSON document on
standard input instead of variables: the script then reads the session
identifier, and the directory of the session (``cwd``), from that document.

``start`` (SessionStart) injects the state of the workspace: the active tasks
and the open sessions, as the status reader resolves them. It runs on every
start of a session, also after a resume or a compaction, and keeps the first
start time of the session, so that the reminder at stop sees all of its work.

``stop`` (Stop) reminds at most once per session, and only when the journal of
an open session row changed since this session started. A session that only
chats, or that registered nothing, is left alone. The reminder never blocks.

Each run appends one line to ``<workspace>/hooks/log.jsonl``. The session
identifier comes from ``--session`` or from the environment variable a harness
injects; only a short hash of it is stored. A marker of a session that did not
start for MARKER_DAYS days is removed.

The hook is declared once for a harness and acts only in a session whose
directory is the workspace or lies inside it. The directory comes from the
variable a harness injects (``ZCODE_PROJECT_DIR`` or ``CLAUDE_PROJECT_DIR``),
else from the event document on standard input (``--session -``), else from
the working directory. In any other session the script ends at once and
writes nothing.
"""

import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

EVENT_NAMES = {"start": "SessionStart", "stop": "Stop"}
SESSION_VARIABLES = ("CLAUDE_SESSION_ID", "ZCODE_SESSION_ID")
PROJECT_VARIABLES = ("ZCODE_PROJECT_DIR", "CLAUDE_PROJECT_DIR")
MARKER_DAYS = 30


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
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
    except Exception:
        pass


def prune(workspace):
    """Remove the markers of sessions that did not start for MARKER_DAYS days."""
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
        except OSError:
            pass


def remember(workspace, session_id):
    """Write the marker of a session and keep its first start time."""
    path = marker_path(workspace, session_id)
    previous = read_marker(path) or {}
    now = time.time()
    started = previous.get("started")
    if not isinstance(started, (int, float)):
        started = now
    write_marker(path, {"started": min(started, now), "reminded": bool(previous.get("reminded"))})


def answer(event, text):
    return json.dumps({"hookSpecificOutput": {"hookEventName": EVENT_NAMES[event], "additionalContext": text}}, ensure_ascii=False)


def start_text(summary):
    lines = ["Workspace state at session start, resolved from %s:" % summary["status"], ""]
    lines.append("Active tasks: %d" % len(summary["active_tasks"]))
    lines += ["  " + line for line in summary["active_tasks"]]
    lines.append("")
    lines.append("Open sessions: %d" % len(summary["open_sessions"]))
    lines += ["  %s  %s  %s" % (s["date"], s["session"], s["state"]) for s in summary["open_sessions"]]
    lines.append("")
    lines.append("Follow the protocol in AGENTS.md: claim a line in the session registry before editing shared files, and close it at the end.")
    return "\n".join(lines)


def stop_text(count):
    return (
        "%d row(s) of the session registry are still open, and a journal linked to them changed during this session. "
        "If one of them is yours and the work is finished, close it: update your journal and your line in sessions/INDEX.md, then STATUS.md. "
        "If the work continues, do nothing; this reminder comes once per session." % count
    )


def touched_rows(summary, started):
    """Return the open session rows whose journal changed since the session started."""
    touched = []
    for session in summary["open_sessions"]:
        try:
            modified = os.path.getmtime(session["journal"]) if session["journal"] else 0
        except OSError:
            modified = 0
        if modified >= started:
            touched.append(session["session"])
    return touched


def summarize(workspace):
    """Build the workspace summary with the status reader that sits next to this script.

    The reader is imported here, not at the top of the file, so that a missing
    or broken reader is one more error the hook reports and survives.
    """
    import status  # noqa: E402

    return status.summarize(argparse.Namespace(workspace=workspace))


def start(workspace, session_id, source):
    try:
        summary = summarize(workspace)
    except Exception as error:
        log(workspace, "start", {"session": session_id, "project": source, "ok": False, "error": str(error)[:200]})
        return
    if session_id:
        remember(workspace, session_id)
        prune(workspace)
    log(workspace, "start", {"session": session_id, "project": source, "ok": True, "active_tasks": len(summary["active_tasks"]), "open_sessions": len(summary["open_sessions"])})
    print(answer("start", start_text(summary)))


def stop(workspace, session_id, source):
    state = read_marker(marker_path(workspace, session_id)) if session_id else None
    if not state or state.get("reminded"):
        log(workspace, "stop", {"session": session_id, "project": source, "reminded": False, "reason": "no start in this session" if not state else "already reminded"})
        return
    try:
        summary = summarize(workspace)
    except Exception as error:
        log(workspace, "stop", {"session": session_id, "project": source, "reminded": False, "error": str(error)[:200]})
        return
    touched = touched_rows(summary, state.get("started", 0))
    if not touched:
        log(workspace, "stop", {"session": session_id, "project": source, "reminded": False, "reason": "no open row touched", "open_sessions": len(summary["open_sessions"])})
        return
    state["reminded"] = True
    write_marker(marker_path(workspace, session_id), state)
    log(workspace, "stop", {"session": session_id, "project": source, "reminded": True, "rows": len(touched)})
    print(answer("stop", stop_text(len(touched))))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Remind a session of the workspace protocol; never blocks.")
    parser.add_argument("event", choices=("start", "stop"))
    parser.add_argument("--workspace", default=".", help="workspace directory (default: current directory)")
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
    workspace = os.path.abspath(args.workspace)
    project, source = project_directory(stated)
    if not inside(project, workspace):  # a session of another workspace: nothing to remind, nothing to log
        return 0
    try:
        (start if args.event == "start" else stop)(workspace, session_id, source)
    except Exception as error:  # a hook must never break a session
        try:
            log(workspace, args.event, {"session": session_id, "project": source, "ok": False, "error": type(error).__name__})
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
