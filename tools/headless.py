#!/usr/bin/env python3
"""Name the model a headless handoff into harness A gets, and run one.

The standard library only::

    python -I tools/headless.py select [--cwd <dir>] [--settings <file>] [--provider-config <file>]
    python -I tools/headless.py run <entry> --cwd <dir> (--prompt "<text>" | --file <file>)
                               [--resume <id> | --continue] [--mode <mode>] [--allow-tools]
                               [--settings <file>] [--provider-config <file>] [--log-dir <dir>]
                               [--session-db <file>] [--timeout <seconds>] [--runtime <program>] [--json]

``select`` reads the settings of the application and names the model a new headless
session in the workspace gets: the selection of the workspace first, then the global
current selection, then the configured default of the provider configuration. Provider,
model and reasoning options are kept as they are written.

``run`` sends one prompt through the bundled entry of the application and reads back from
the log of the application which provider and model served the turn. For a new session
that must be the selection ``select`` names; when it is not, the run ends with code 5,
since a provider or a model was chosen at random. A continued session keeps the selection
stored in it: that selection is read from the session storage of the application, the
current selection is named next to it and a difference is reported. No model is switched,
since the entry takes none as an argument; a continued session served by another model
than the one stored in it ends with code 5.

The shell and the writing tools are removed unless ``--allow-tools`` is given, and a mode
is always given to the entry, ``plan`` unless ``--mode`` says otherwise: as shipped the
entry takes ``yolo`` for a prompt when no mode is named. What is removed or kept reaches a
subagent the session starts, and so does the mode. The mode given is what was asked for.
The run reads from the log of the application which mode the application configured the
session with, prints both, and ends with code 8 when they differ; when the log holds no
record of it, the run says that the mode is not verified. The removal of the writing tools
is what keeps a run read-only: a mode alone does not.

``--timeout`` is the limit of the entry. When it is over, the tool ends the entry and
exits with code 7; the session the entry started stays in the storage of the application,
with its turn not completed. A limit set by the launcher of this tool is another limit:
when it ends the tool first, the entry is not ended with it (it was observed to run its
turn to the end), and no report and no exit code of the tool comes out. The limit of the
launcher is made the longer one.

The entry is run with ``node`` from PATH, or with the program ``--runtime`` names. The
variables the application injects into a session are not passed on, so the run answers as
it would from another process. Nothing of the configuration or of the credentials of the
application is written, and no value of them is printed: the settings and the provider
configuration are read for the selection alone, and the session storage for the selection
a continued session stores, opened for reading alone. Into a pipe or a file the tool
writes UTF-8, whatever the locale of the system; into a terminal, the encoding of the terminal.

Exit codes:
    0  done
    2  the settings, the provider configuration or the file of the prompt cannot be read,
       or a file does not hold JSON
    3  no selection: the application holds none for the workspace, none globally and no
       configured default — a selection is required
    4  a wrong argument, or a timeout that is not a number of seconds greater than zero
    5  a new session was served by another provider or model than the selection, or a
       continued session by another model than the one stored in it
    6  the entry itself failed; its message is printed as it is
    7  the entry did not end in the seconds of --timeout and was ended
    8  the mode the application configured the session with is not the mode given
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

try:
    import sqlite3
except ImportError:  # a build of the interpreter without the module
    sqlite3 = None

EXIT_UNREADABLE = 2
EXIT_NO_SELECTION = 3
EXIT_BAD_INPUT = 4
EXIT_OTHER_MODEL = 5
EXIT_ENTRY_FAILED = 6
EXIT_TIMED_OUT = 7
EXIT_OTHER_PERMISSION = 8

HOME = os.path.expanduser("~")
DEFAULT_SETTINGS = os.path.join(HOME, ".zcode", "v2", "setting.json")
DEFAULT_PROVIDER_CONFIG = os.path.join(HOME, ".zcode", "v2", "provider_config.json")
DEFAULT_LOG_DIR = os.path.join(HOME, ".zcode", "cli", "log")
DEFAULT_SESSION_DB = os.path.join(HOME, ".zcode", "cli", "db", "db.sqlite")
PREFIX = "ZCODE_"
PASSED_ON = ("ZCODE_DATA_BASE_DIR", "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE", "ZCODE_BUILTIN_PROVIDER_CONFIG_FILE")
REMOVED_TOOLS = "Bash,Edit,Write"
SERVED_EVENT = "model.request.completed"
MODE_EVENT = "bootstrap.app.startup.runtime_config.completed"
STORED_ENTRY = "runtime/model_selection"
SOURCES = ("the workspace", "the global selection", "the configured default")
STORED = "stored in the session"
TOOLS = {"removed": "the shell and the writing tools are removed, also for a subagent: the run is read-only",
         "kept": "the shell and the writing tools are kept, also for a subagent (--allow-tools): nothing here keeps the run read-only"}
IN_THAT_MODE = {"removed": "The shell and the writing tools were removed, so the run stayed read-only in that mode.",
                "kept": "The shell and the writing tools were kept (--allow-tools), so the session, and a subagent it started, could act in that mode."}


class Parser(argparse.ArgumentParser):
    """A wrong argument ends with code 4, the code the tools share for a bad input."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print("error: %s" % message, file=sys.stderr)
        sys.exit(EXIT_BAD_INPUT)


class HeadlessError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read_json(path, what):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except OSError as error:
        raise HeadlessError(EXIT_UNREADABLE, "the %s cannot be read: %s" % (what, error.strerror or error))
    except ValueError:
        raise HeadlessError(EXIT_UNREADABLE, "the %s does not hold JSON: %s" % (what, path))


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except (OSError, ValueError) as error:
        raise HeadlessError(EXIT_UNREADABLE, "the file of the prompt cannot be read: %s" % (error.strerror or error))


def complete(selection):
    """A selection with a provider and a model, with its options kept; None for any other shape."""
    if not isinstance(selection, dict):
        return None
    provider, model = selection.get("providerId"), selection.get("modelId")
    if not (isinstance(provider, str) and provider and isinstance(model, str) and model):
        return None
    kept = {"providerId": provider, "modelId": model}
    if isinstance(selection.get("options"), dict) and selection["options"]:
        kept["options"] = dict(selection["options"])
    return kept


def same_selection(first, second):
    """Whether two selections name one provider and one model; the options may differ."""
    return bool(first and second) and (first["providerId"], first["modelId"]) == (second["providerId"], second["modelId"])


def same_folder(first, second):
    try:
        return os.path.normcase(os.path.normpath(first)) == os.path.normcase(os.path.normpath(second))
    except TypeError:
        return False


def from_settings(settings, cwd):
    """The selection of the workspace, else the global one, with the name of its source."""
    by_workspace = settings.get("currentModelSelectionByWorkspace") if isinstance(settings, dict) else None
    if isinstance(by_workspace, dict):
        chosen = complete(by_workspace.get(cwd)) or complete(by_workspace.get(os.path.normpath(cwd)))
        if chosen is None:
            chosen = next((complete(selection) for folder, selection in by_workspace.items() if same_folder(folder, cwd)), None)
        if chosen is not None:
            return chosen, 0
    return complete(settings.get("currentModelSelection") if isinstance(settings, dict) else None), 1


def select(cwd, settings_path, provider_config_path):
    """The selection a new headless session in the folder gets, and the index of its source."""
    chosen, source = from_settings(read_json(settings_path, "settings of the application"), os.path.abspath(cwd))
    if chosen is None and os.path.isfile(provider_config_path):
        chosen = complete(read_json(provider_config_path, "provider configuration").get("defaultModelSelection"))
        source = 2
    if chosen is None:
        raise HeadlessError(EXIT_NO_SELECTION, "no model is selected for %s: the application holds no selection for the workspace, none globally and no configured default. "
                                                "Select a model in the application for the workspace or globally, or configure a default; a provider or a model is not chosen at random." % os.path.abspath(cwd))
    return chosen, source


def shown(selection):
    text = "%s/%s" % (selection["providerId"], selection["modelId"])
    return text + (", options: %s" % json.dumps(selection["options"], sort_keys=True) if "options" in selection else "")


def stored_selection(session_db, session_id):
    """The selection a persisted session stores, from the session storage of the application; else None and why not.

    The storage is opened for reading alone and asked by the identifier of the session alone. Its layout was
    observed and is not a documented interface, so anything that is not there is named and nothing is assumed.
    """
    if sqlite3 is None:
        return None, "this interpreter cannot read a database"
    if not os.path.isfile(session_db):
        return None, "the session storage of the application is not found"
    try:
        connection = sqlite3.connect("file:" + urllib.request.pathname2url(os.path.abspath(session_db)) + "?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return None, "the session storage of the application cannot be opened"
    try:
        row = connection.execute("select data from session_entry where session_id = ? and type = ? order by time_created desc limit 1", (session_id, STORED_ENTRY)).fetchone()
    except sqlite3.Error:
        return None, "the session storage of the application cannot be read"
    finally:
        connection.close()
    if row is None:
        return None, "the application holds no selection stored for this session"
    if not isinstance(row[0], str):
        return None, "the selection stored for this session cannot be read"
    try:
        document = json.loads(row[0])
    except ValueError:
        return None, "the selection stored for this session cannot be read"
    if not isinstance(document, dict):
        return None, "the record stored for this session is not an object"
    stored = complete(document.get("modelSelection"))
    if stored is None:
        return None, "the selection stored for this session names no provider and model"
    return stored, None


def clean_environment():
    """The environment of a plain shell: what the application injects into a session is dropped, the names that point at files stay."""
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(PREFIX) or name in PASSED_ON}


def records(log_dir, session_id, days):
    """The records of the log of the application that belong to one session, in the order they were written."""
    for day in sorted(set(days)):
        try:
            with open(os.path.join(log_dir, "zcode-%s.jsonl" % day), encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if session_id not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(record, dict) and record.get("sessionId") == session_id:
                        yield record
        except OSError:
            continue


def from_log(log_dir, session_id, days):
    """What the log of the application holds for one session: the provider and the model that served its main turns (the last
    one when there are several), and the mode the application configured the session with at its last start; None for either
    when the log holds none."""
    served = mode = None
    for record in records(log_dir, session_id, days):
        context = record.get("context")
        if not isinstance(context, dict):
            continue
        if record.get("event") == SERVED_EVENT and context.get("querySource") == "main_turn" and context.get("providerId") and context.get("modelId"):
            served = {"providerId": context["providerId"], "modelId": context["modelId"]}
        elif record.get("event") == MODE_EVENT and isinstance(context.get("mode"), str) and context["mode"]:
            mode = context["mode"]
    return served, mode


def parse_answer(stdout):
    """The document the entry prints with --json, or the text alone when it printed no document."""
    try:
        document = json.loads(stdout)
    except ValueError:
        return {}, stdout.strip()
    return (document, document.get("response", "")) if isinstance(document, dict) else ({}, stdout.strip())


def current_selection(cwd, args):
    """The selection a new session would get now; for a continued session its absence is reported and stops nothing."""
    try:
        chosen, source = select(cwd, args.settings, args.provider_config)
        return chosen, SOURCES[source]
    except HeadlessError as error:
        return None, "the settings of the application cannot be read" if error.code == EXIT_UNREADABLE else "none is selected now"


def run(args):
    cwd = os.path.abspath(args.cwd)
    resumed, latest = bool(args.resume), getattr(args, "continue")
    continued = resumed or latest
    if args.timeout <= 0:
        raise HeadlessError(EXIT_BAD_INPUT, "--timeout is %d: name a number of seconds greater than zero" % args.timeout)
    chosen = source = None
    if not continued:
        chosen, source = select(cwd, args.settings, args.provider_config)
    prompt = args.prompt if args.prompt is not None else read_text(args.file)
    stored, exposed = stored_selection(args.session_db, args.resume) if resumed else (None, None)
    current, current_source = current_selection(cwd, args) if continued else (None, None)
    command = [args.runtime, args.entry, "--prompt", prompt, "--cwd", cwd, "--mode", args.mode, "--json"]
    command += ["--resume", args.resume] if resumed else ["--continue"] if latest else []
    if not args.allow_tools:
        command += ["--disallowed-tools", REMOVED_TOOLS]
    started = time.strftime("%Y-%m-%d")
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=clean_environment(), cwd=cwd, timeout=args.timeout)
    except OSError as error:
        raise HeadlessError(EXIT_ENTRY_FAILED, "the entry cannot be started: %s" % (error.strerror or error))
    except subprocess.TimeoutExpired:
        raise HeadlessError(EXIT_TIMED_OUT, "the entry did not end in %d seconds and was ended. The session it started stays in the storage of the application with its turn not completed, "
                                             "where the application lists it; name more seconds with --timeout for a longer prompt." % args.timeout)
    noise = [line for line in done.stderr.splitlines() if line.strip()]
    if done.returncode != 0:
        message = next((line for line in reversed(noise) if line.startswith("Error")), noise[-1] if noise else "(no message)")
        raise HeadlessError(EXIT_ENTRY_FAILED, "the entry ended with code %d: %s" % (done.returncode, message[:600]))
    document, response = parse_answer(done.stdout)
    session_id = document.get("sessionId")
    days = (started, time.strftime("%Y-%m-%d"))
    served = mode = None
    if session_id:
        served, mode = from_log(args.log_dir or DEFAULT_LOG_DIR, session_id, days)
    if latest and session_id:
        stored, exposed = stored_selection(args.session_db, session_id)
    tools = "kept" if args.allow_tools else "removed"
    problems = []
    if mode and mode != args.mode:
        problems.append((EXIT_OTHER_PERMISSION, "the application configured the session with the mode %s and not with the mode %s given: the mode given is not what the session received. %s" % (
            mode, args.mode, IN_THAT_MODE[tools])))
    if session_id and served:
        if not continued and not same_selection(served, chosen):
            problems.append((EXIT_OTHER_MODEL, "the turn was served by %s/%s and not by the selection %s (%s): a provider or a model was chosen at random. "
                                               "The entry does not take the selection of the application." % (served["providerId"], served["modelId"], shown(chosen), SOURCES[source])))
        elif continued and stored and not same_selection(served, stored):
            problems.append((EXIT_OTHER_MODEL, "the turn was served by %s/%s and not by the selection stored in the session, %s: the model of the continued session changed. "
                                               "This tool names no model to the entry, so the change was made elsewhere." % (served["providerId"], served["modelId"], shown(stored))))
    if problems:
        raise HeadlessError(problems[0][0], "\n".join(message for _code, message in problems))
    return {"selection": stored if continued else chosen, "source": STORED if continued else SOURCES[source],
            "stored": exposed if continued else None, "current": current, "currentSource": current_source,
            "sessionId": session_id, "served": served, "response": response, "noise": noise,
            "permission": {"asked": args.mode, "recorded": mode}, "writingTools": tools, "timeoutSeconds": args.timeout}


def report(result, as_json):
    if as_json:
        print(json.dumps({name: value for name, value in result.items() if name != "noise"}, ensure_ascii=False, sort_keys=True))
        return
    for line in result["noise"]:
        print(line, file=sys.stderr)
    tools = result["writingTools"]
    continued = result["source"] == STORED
    stored = result["selection"] if continued else None
    if result["selection"]:
        print("Selection: %s (%s)" % (shown(result["selection"]), result["source"]))
    else:
        print("Selection: not exposed (%s); whether the session kept its selection is not known from the storage" % (result["stored"] or "the entry named no session"))
    if continued:
        if not result["current"]:
            print("Current:   %s" % result["currentSource"])
        elif stored is None:
            print("Current:   %s (%s); the stored selection is not exposed, so a difference is not known" % (shown(result["current"]), result["currentSource"]))
        else:
            same = same_selection(result["current"], stored)
            print("Current:   %s (%s)%s" % (shown(result["current"]), result["currentSource"], ", the same as the stored one" if same else
                                            "; it differs from the stored one, and the session keeps its own: the entry takes no model"))
    print("Session:   %s" % (result["sessionId"] or "(not named by the entry)"))
    served = result["served"]
    if not served:
        print("Served by: not found in the log of the application; the model is not verified")
    elif not continued or not stored:
        print("Served by: %s/%s" % (served["providerId"], served["modelId"]))
    else:
        print("Served by: %s/%s, the selection stored in the session" % (served["providerId"], served["modelId"]))
    asked, recorded = result["permission"]["asked"], result["permission"]["recorded"]
    if recorded:
        print("Permission: asked %s; recorded %s, the mode the application configured the session with" % (asked, recorded))
    else:
        print("Permission: asked %s; not recorded in the log of the application, so the mode is not verified. %s" % (asked, TOOLS[tools][0].upper() + TOOLS[tools][1:]))
    print("Tools:     %s" % TOOLS[tools])
    print("Limit:     %d seconds for the entry" % result["timeoutSeconds"])
    print("Answer:")
    print(result["response"])


def main(argv=None):
    parser = Parser(description="Name the model a headless handoff into harness A gets, and run one.")
    commands = parser.add_subparsers(dest="command", required=True)
    naming = commands.add_parser("select", help="name the model a new headless session in the folder gets")
    naming.add_argument("--cwd", default=os.getcwd(), help="the folder of the session (default: the current directory)")
    naming.add_argument("--settings", default=DEFAULT_SETTINGS, help="the settings file of the application")
    naming.add_argument("--provider-config", default=DEFAULT_PROVIDER_CONFIG, help="the provider configuration of the application")
    naming.add_argument("--json", action="store_true", help="print one JSON document")
    running = commands.add_parser("run", help="send one prompt through the bundled entry of the application")
    running.add_argument("entry", help="the bundled entry of the application")
    running.add_argument("--runtime", default="node", help="the program that runs the entry (default: node from PATH)")
    running.add_argument("--cwd", required=True, help="the folder of the session")
    prompt = running.add_mutually_exclusive_group(required=True)
    prompt.add_argument("--prompt", help="the text of the prompt")
    prompt.add_argument("--file", help="a file that holds the prompt")
    session = running.add_mutually_exclusive_group()
    session.add_argument("--resume", help="resume a persisted session by its identifier")
    session.add_argument("--continue", action="store_true", help="resume the latest session of the folder")
    running.add_argument("--mode", default="plan", help="the permission mode asked of the entry (default: plan; the entry alone would take yolo)")
    running.add_argument("--allow-tools", action="store_true", help="keep the shell and the writing tools; by default they are removed")
    running.add_argument("--settings", default=DEFAULT_SETTINGS, help="the settings file of the application")
    running.add_argument("--provider-config", default=DEFAULT_PROVIDER_CONFIG, help="the provider configuration of the application")
    running.add_argument("--log-dir", default="", help="the folder of the log of the application (default: under the home folder)")
    running.add_argument("--session-db", default=DEFAULT_SESSION_DB, help="the session storage of the application, read for the selection of a resumed session")
    running.add_argument("--timeout", type=int, default=900, help="seconds the entry may take, more than zero (default: 900)")
    running.add_argument("--json", action="store_true", help="print one JSON document")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    try:
        if args.command == "select":
            chosen, source = select(args.cwd, args.settings, args.provider_config)
            document = {"selection": chosen, "source": SOURCES[source]}
            if args.json:
                print(json.dumps(document, ensure_ascii=False, sort_keys=True))
            else:
                print("%s (%s)" % (shown(chosen), SOURCES[source]))
            return 0
        report(run(args), args.json)
        return 0
    except HeadlessError as error:
        print("error: %s" % str(error).replace("\n", "\nerror: "), file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
