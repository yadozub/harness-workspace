#!/usr/bin/env python3
"""Render the protocol log of a session as Markdown a person can read.

The standard library only::

    python -I tools/transcript.py <export.zip | wire.jsonl> [--max <chars>] [--full] [--out <file>]

An export of a session of harness B, as its local server returns it, holds the protocol
log of every agent under ``agents/<agent>/wire.jsonl`` (wire protocol 1.5, B-E16 of the
capability matrix); a log can be given on its own. The view shows each turn in order:
the prompt of the user, what was injected into the session, the text the agent wrote,
each tool call with its command or its arguments and the start of its result, and how
the turn ended. A thinking part and a tool result are cut to ``--max`` characters, 400
unless given; ``--full`` shows them whole. The records of the profile, of the tool
schemas, of the context and of the usage are left out and counted in the header, and so
is a record the tool does not know; a line that cannot be read is counted the same way.
Nothing else is read from an archive, neither the manifest nor the logs. The view holds
what the session held.

Exit codes:
    0  written
    3  the file is neither an archive nor a log, cannot be read, or the archive holds no log
    4  ``--max`` is not a positive number
    6  the output file cannot be written
"""

import argparse
import json
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone

EXIT_BAD_FILE = 3
EXIT_BAD_INPUT = 4
EXIT_IO = 6
DEFAULT_MAX = 400
LOG = "/wire.jsonl"
# records of the log that carry nothing of a turn: the profile, the tool schemas, the usage, the history of the files, the end of a prompt
LEFT_OUT = (
    "metadata",
    "environment.set_binding",
    "profile.bind",
    "permission.set_mode",
    "changeNotifier.snapshot",
    "tools.settled",
    "tool_select.initialized",
    "llm.tools_snapshot",
    "usage.record",
    "file_history.tracked",
    "file_history.checkpoint",
    "prompt.completed",
    "plugin.session_start",
)
BACKTICKS = re.compile(r"`+")


class ViewError(Exception):
    """An explicit failure; ``code`` is the process exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def logs_of(path):
    """The protocol logs of a file: a log on its own, or every one under ``agents/`` of an archive, the main agent first."""
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as archive:
                wanted = [name for name in archive.namelist() if name.startswith("agents/") and name.endswith(LOG)]
                if not wanted:
                    raise ViewError(EXIT_BAD_FILE, "no protocol log under agents/ in the archive: %s" % path)
                wanted.sort(key=lambda name: (name.split("/")[1] != "main", name))
                return [(name.split("/")[1], archive.read(name).decode("utf-8", errors="replace")) for name in wanted]
        except (OSError, zipfile.BadZipFile) as error:
            raise ViewError(EXIT_BAD_FILE, "cannot read the archive %s: %s" % (path, error))
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                return [("main", handle.read())]
        except OSError as error:
            raise ViewError(EXIT_BAD_FILE, "cannot read %s: %s" % (path, error))
    raise ViewError(EXIT_BAD_FILE, "neither an archive nor a file: %s" % path)


def text_of(blocks):
    """The text of the blocks of a prompt or of a message; a block that is not text is named."""
    parts = []
    for block in blocks if isinstance(blocks, list) else []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text") or "")
        else:
            parts.append("[%s block]" % (block.get("type") if isinstance(block, dict) else type(block).__name__))
    return "\n".join(parts)


def arguments(event):
    """What a tool was called with: its command and its folder when the log shows a command, else its arguments on one line."""
    display = event.get("display") if isinstance(event.get("display"), dict) else {}
    if display.get("kind") == "command" and display.get("command"):
        return display["command"], display.get("cwd")
    return json.dumps(event.get("args") if event.get("args") is not None else {}, ensure_ascii=False), None


def read(text):
    """Read one protocol log into its turns, and count what was left out and what could not be read."""
    log = {"protocol": "", "turns": [], "injections": [], "left_out": Counter(), "unknown": Counter(), "unreadable": 0, "records": 0}
    turn = None
    for line in text.split("\n"):  # a record ends at a line feed; U+0085, U+2028 and U+2029 are legal inside a JSON string
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            log["unreadable"] += 1
            continue
        if not isinstance(record, dict):
            log["unreadable"] += 1
            continue
        log["records"] += 1
        kind = record.get("type")
        if kind == "metadata":
            log["protocol"] = str(record.get("protocol_version") or "")
            log["left_out"][kind] += 1
        elif kind == "turn.prompt":
            turn = {"id": record.get("turnId"), "time": record.get("time"), "prompt": text_of(record.get("input")), "injections": [], "parts": [], "end": None}
            log["turns"].append(turn)
        elif kind == "context.append_message":
            message = record.get("message") if isinstance(record.get("message"), dict) else {}
            origin = message.get("origin") if isinstance(message.get("origin"), dict) else {}
            if origin.get("kind") != "injection":
                log["left_out"][kind] += 1
            else:
                injected = {"variant": str(origin.get("variant") or "injection"), "text": text_of(message.get("content"))}
                (turn["injections"] if turn else log["injections"]).append(injected)
        elif kind == "context.append_loop_event":
            event = record.get("event") if isinstance(record.get("event"), dict) else {}
            step = event.get("type")
            if turn is None:  # a turn that began before the log did
                turn = {"id": event.get("turnId"), "time": event.get("time"), "prompt": "", "injections": [], "parts": [], "end": None}
                log["turns"].append(turn)
            if step == "content.part":
                part = event.get("part") if isinstance(event.get("part"), dict) else {}
                if part.get("type") in ("text", "think"):
                    turn["parts"].append([part["type"], part.get(part["type"]) or "", event.get("durationMs")])
                else:
                    log["unknown"]["part: %s" % part.get("type")] += 1
            elif step == "tool.call":
                what, where = arguments(event)
                turn["parts"].append(["call", {"id": event.get("toolCallId"), "name": str(event.get("name") or "?"), "what": what, "where": where, "result": None}])
            elif step == "tool.result":
                for part in reversed(turn["parts"]):
                    if part[0] == "call" and part[1]["id"] == event.get("toolCallId"):
                        part[1]["result"] = event.get("result") if isinstance(event.get("result"), dict) else {"output": event.get("result")}
                        break
                else:
                    log["unknown"]["tool.result without a call"] += 1
            elif step not in ("step.begin", "step.end"):
                log["unknown"]["loop: %s" % step] += 1
        elif kind == "turn.ended":
            if turn is not None:
                turn["end"] = {"reason": record.get("reason"), "durationMs": record.get("durationMs")}
        elif kind in LEFT_OUT:
            log["left_out"][kind] += 1
        else:
            log["unknown"][str(kind)] += 1
    return log


def clock(milliseconds):
    """A moment of the log in UTC; a dash when the record has none."""
    if not isinstance(milliseconds, (int, float)):
        return "—"
    return datetime.fromtimestamp(milliseconds / 1000, timezone.utc).strftime("%H:%M:%S") + " UTC"


def lasted(milliseconds):
    """A duration of the log: in milliseconds under a second, else in seconds with one decimal."""
    if not isinstance(milliseconds, (int, float)):
        return "—"
    return "%d ms" % round(milliseconds) if milliseconds < 1000 else "%.1f s" % (milliseconds / 1000)


def cut(text, limit, whole):
    """A text as the view shows it, and how many characters were left out of it."""
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    if whole or len(text) <= limit:
        return text, 0
    shown = text[:limit].rstrip()
    return shown, len(text) - len(shown)


def fenced(text):
    """A text in a code block whose fence is longer than any run of backticks in the text."""
    fence = "`" * max(3, max((len(match.group(0)) for match in BACKTICKS.finditer(text)), default=0) + 1)
    return "\n".join([fence, text.rstrip("\n"), fence])


def starts(text):
    """The first line of a text, short."""
    line = next((line for line in text.split("\n") if line.strip()), "")
    return "%s%s" % (line[:80], "…" if len(line) > 80 else "")


def quoted(text):
    return "\n".join("> " + line if line else ">" for line in text.split("\n"))


def injected(label, item):
    return "[%s: %s, %d characters; starts: %s]" % (label, item["variant"], len(item["text"]), starts(item["text"]))


def call_line(call):
    """A tool call: its name, then its command as code, or in a code block when the command holds a line break or a backtick."""
    where = " (in %s)" % call["where"] if call.get("where") else ""
    if "\n" in call["what"] or "`" in call["what"]:
        return "**%s** —%s\n%s" % (call["name"], where, fenced(call["what"]))
    return "**%s** — `%s`%s" % (call["name"], call["what"], where)


def render(log, limit, whole):
    """The turns of one log as Markdown lines, with the number of blocks that were cut."""
    lines, cuts = [], 0
    for item in log["injections"]:
        lines += [injected("Injected before the first turn", item), ""]
    for number, turn in enumerate(log["turns"], 1):
        lines += ["### Turn %d — %s" % (number, clock(turn["time"])), ""]
        if turn["prompt"]:
            lines += [quoted(turn["prompt"].rstrip("\n")), ""]
        for item in turn["injections"]:
            lines += [injected("Injected", item), ""]
        for part in turn["parts"]:
            if part[0] == "text":
                lines += [part[1], ""]
                continue
            if part[0] == "think":
                shown, lost = cut(part[1], limit, whole)
                cuts += bool(lost)
                lines += [quoted("*thinking, %s:* %s%s" % (lasted(part[2]), shown, " … %d more characters" % lost if lost else "")), ""]
                continue
            call = part[1]
            lines.append(call_line(call))
            if call["result"] is None:
                lines += ["", "_no result in this log_", ""]
                continue
            result = call["result"]
            shown, lost = cut(result.get("output"), limit, whole)
            cuts += bool(lost)
            lines += [""] + fenced(shown if shown.strip() else "(no output)").split("\n")
            lines += ["", "_%s, %s%s_" % ("error" if result.get("isError") else "result", lasted(result.get("durationMs")), "; %d more characters" % lost if lost else ""), ""]
        if turn["end"]:
            lines += ["_The turn ended: %s, %s._" % (turn["end"]["reason"], lasted(turn["end"]["durationMs"])), ""]
        else:
            lines += ["_The turn has no end in this log._", ""]
    if not log["turns"]:
        lines += ["_No turn in this log._", ""]
    return lines, cuts


def view(logs, limit, whole):
    """The view of every log of an export as one Markdown text."""
    read_logs = [(name, read(text)) for name, text in logs]
    left_out, unknown, unreadable = Counter(), Counter(), 0
    for _, log in read_logs:
        left_out.update(log["left_out"])
        unknown.update(log["unknown"])
        unreadable += log["unreadable"]
    bodies, cuts = [], 0
    for name, log in read_logs:
        lines, cut_here = render(log, limit, whole)
        cuts += cut_here
        bodies += ["## %s" % name, ""] + lines
    lines = ["# View of a session export", ""]
    lines.append("- Protocol: %s" % (", ".join(sorted({log["protocol"] for _, log in read_logs if log["protocol"]})) or "not stated"))
    lines.append("- Logs: %s" % ", ".join("%s, %d records and %d turn%s" % (name, log["records"], len(log["turns"]), "" if len(log["turns"]) == 1 else "s") for name, log in read_logs))
    if left_out:
        lines.append("- Left out: %s" % ", ".join("%s %d" % item for item in sorted(left_out.items())))
    if unknown:
        lines.append("- Not known: %s" % ", ".join("%s %d" % item for item in sorted(unknown.items())))
    if unreadable:
        lines.append("- Lines that could not be read: %d" % unreadable)
    if not whole:
        lines.append("- Thinking parts and tool results are cut to %d characters; %d block%s cut, --full shows them whole" % (limit, cuts, " was" if cuts == 1 else "s were"))
    return "\n".join(lines + [""] + bodies).rstrip("\n") + "\n"


def write(out, text):
    try:
        with open(out, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    except OSError as error:
        raise ViewError(EXIT_IO, "cannot write %s: %s" % (out, error))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Render the protocol log of a session of a harness as Markdown.")
    parser.add_argument("path", help="an export of a session, a zip archive, or a protocol log on its own")
    parser.add_argument("--max", default=str(DEFAULT_MAX), help="characters shown of a thinking part and of a tool result (default: 400)")
    parser.add_argument("--full", action="store_true", help="show thinking parts and tool results whole")
    parser.add_argument("--out", default="", help="write the view to this file instead of standard output")
    args = parser.parse_args(argv)
    try:
        try:
            limit = int(args.max)
        except ValueError:
            raise ViewError(EXIT_BAD_INPUT, "--max is not a number: %r" % args.max)
        if limit < 1:
            raise ViewError(EXIT_BAD_INPUT, "--max is not a positive number: %d" % limit)
        text = view(logs_of(args.path), limit, args.full)
        if args.out:
            write(args.out, text)
        else:
            sys.stdout.write(text)
        return 0
    except ViewError as error:
        print("error: %s" % error, file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
