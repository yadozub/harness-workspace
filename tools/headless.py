#!/usr/bin/env python3
"""Name the model a headless handoff into harness A gets, and run one.

The standard library only::

    python -I tools/headless.py select [--cwd <dir>] [--settings <file>] [--provider-config <file>]
    python -I tools/headless.py run <entry> --cwd <dir> (--prompt "<text>" | --file <file>)
                               [--resume <id> | --continue] [--mode <mode>] [--allow-tools]
                               [--settings <file>] [--provider-config <file>] [--log-dir <dir>]
                               [--runtime <program>] [--json]

``select`` reads the settings of the application and names the model a new headless
session in the workspace gets: the selection of the workspace first, then the global
current selection, then the configured default of the provider configuration. Provider,
model and reasoning options are kept as they are written.

``run`` sends one prompt through the bundled entry of the application and reads back from
the log of the application which provider and model served the turn. For a new session
that must be the selection ``select`` names; when it is not, the run ends with code 5,
since a provider or a model was chosen at random. A continued session keeps the selection
stored in it and is reported, not compared. The writing tools are removed unless
``--allow-tools`` is given, and the permission mode is ``plan`` unless ``--mode`` says
otherwise. The entry is run with ``node`` from PATH, or with the program ``--runtime``
names. The variables the application injects into a session are not passed on, so the run
answers as it would from another process. Nothing of the configuration or of the
credentials of the application is written, and no value of them is printed: the settings
and the provider configuration are read for the selection alone.

Exit codes:
    0  done
    2  the settings, the provider configuration or the file of the prompt cannot be read,
       or a file does not hold JSON
    3  no selection: the application holds none for the workspace, none globally and no
       configured default — a selection is required
    4  a wrong argument
    5  a new session was served by another provider or model than the selection
    6  the entry itself failed; its message is printed as it is
"""

import argparse
import json
import os
import subprocess
import sys
import time

EXIT_UNREADABLE = 2
EXIT_NO_SELECTION = 3
EXIT_BAD_INPUT = 4
EXIT_OTHER_MODEL = 5
EXIT_ENTRY_FAILED = 6

HOME = os.path.expanduser("~")
DEFAULT_SETTINGS = os.path.join(HOME, ".zcode", "v2", "setting.json")
DEFAULT_PROVIDER_CONFIG = os.path.join(HOME, ".zcode", "v2", "provider_config.json")
DEFAULT_LOG_DIR = os.path.join(HOME, ".zcode", "cli", "log")
PREFIX = "ZCODE_"
PASSED_ON = ("ZCODE_DATA_BASE_DIR", "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE", "ZCODE_BUILTIN_PROVIDER_CONFIG_FILE")
REMOVED_TOOLS = "Bash,Edit,Write"
SERVED_EVENT = "model.request.completed"
SOURCES = ("the workspace", "the global selection", "the configured default")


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


def clean_environment():
    """The environment of a plain shell: what the application injects into a session is dropped, the names that point at files stay."""
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(PREFIX) or name in PASSED_ON}


def served_by(log_dir, session_id, days):
    """The provider and the model that served the main turns of a session, from the log of the application."""
    served = None
    for day in sorted(set(days)):
        try:
            with open(os.path.join(log_dir, "zcode-%s.jsonl" % day), encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if session_id not in line or '"%s"' % SERVED_EVENT not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    context = record.get("context") if isinstance(record, dict) else None
                    if record.get("sessionId") == session_id and record.get("event") == SERVED_EVENT and isinstance(context, dict) and context.get("querySource") == "main_turn" and context.get("providerId") and context.get("modelId"):
                        served = {"providerId": context["providerId"], "modelId": context["modelId"]}
        except OSError:
            continue
    return served


def parse_answer(stdout):
    """The document the entry prints with --json, or the text alone when it printed no document."""
    try:
        document = json.loads(stdout)
    except ValueError:
        return {}, stdout.strip()
    return (document, document.get("response", "")) if isinstance(document, dict) else ({}, stdout.strip())


def run(args):
    cwd = os.path.abspath(args.cwd)
    resumed, latest = bool(args.resume), getattr(args, "continue")
    continued = resumed or latest
    chosen = source = None
    if not continued:
        chosen, source = select(cwd, args.settings, args.provider_config)
    prompt = args.prompt if args.prompt is not None else read_text(args.file)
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
        raise HeadlessError(EXIT_ENTRY_FAILED, "the entry did not end in %d seconds" % args.timeout)
    noise = [line for line in done.stderr.splitlines() if line.strip()]
    if done.returncode != 0:
        message = next((line for line in reversed(noise) if line.startswith("Error")), noise[-1] if noise else "(no message)")
        raise HeadlessError(EXIT_ENTRY_FAILED, "the entry ended with code %d: %s" % (done.returncode, message[:600]))
    document, response = parse_answer(done.stdout)
    session_id = document.get("sessionId")
    served = served_by(args.log_dir or DEFAULT_LOG_DIR, session_id, (started, time.strftime("%Y-%m-%d"))) if session_id else None
    if not continued and served and (served["providerId"], served["modelId"]) != (chosen["providerId"], chosen["modelId"]):
        raise HeadlessError(EXIT_OTHER_MODEL, "the turn was served by %s/%s and not by the selection %s (%s): a provider or a model was chosen at random. "
                                               "The entry does not take the selection of the application." % (served["providerId"], served["modelId"], shown(chosen), SOURCES[source]))
    return {"selection": chosen, "source": SOURCES[source] if chosen else None, "sessionId": session_id, "served": served, "response": response, "noise": noise}


def report(result, as_json):
    if as_json:
        print(json.dumps({name: value for name, value in result.items() if name != "noise"}, ensure_ascii=False, sort_keys=True))
        return
    for line in result["noise"]:
        print(line, file=sys.stderr)
    if result["selection"]:
        print("Selection: %s (%s)" % (shown(result["selection"]), result["source"]))
    else:
        print("Selection: the one stored in the session")
    print("Session:   %s" % (result["sessionId"] or "(not named by the entry)"))
    print("Served by: %s" % ("%s/%s" % (result["served"]["providerId"], result["served"]["modelId"]) if result["served"] else "not found in the log of the application; the model is not verified"))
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
    running.add_argument("--mode", default="plan", help="the permission mode of the prompt (default: plan)")
    running.add_argument("--allow-tools", action="store_true", help="keep the writing tools; by default they are removed")
    running.add_argument("--settings", default=DEFAULT_SETTINGS, help="the settings file of the application")
    running.add_argument("--provider-config", default=DEFAULT_PROVIDER_CONFIG, help="the provider configuration of the application")
    running.add_argument("--log-dir", default="", help="the folder of the log of the application (default: under the home folder)")
    running.add_argument("--timeout", type=int, default=900, help="seconds the entry may take (default: 900)")
    running.add_argument("--json", action="store_true", help="print one JSON document")
    args = parser.parse_args(argv)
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
        print("error: %s" % error, file=sys.stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
