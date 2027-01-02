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
than the one stored in it ends with code 5. The session is known to the tool by the
identifier in the document the entry prints. When that is not usable text — a number,
null, a list or a lone surrogate — the report names what was printed, nothing is looked
up by it in the log or in the session storage, and the model, the mode and the stored
selection stay unverified.

The shell and the writing tools are removed unless ``--allow-tools`` is given, and a mode
is always given to the entry, ``plan`` unless ``--mode`` says otherwise: as shipped the
entry takes ``yolo`` for a prompt when no mode is named. What is removed or kept reaches a
subagent the session starts, and so does the mode. The mode given is what was asked for.
The run reads from the log of the application which mode the application configured the
session with, prints both, and ends with code 8 when they differ; when the log holds no
record of it, the run says that the mode is not verified. The removal of the writing tools
is what keeps a run read-only: a mode alone does not.

``--timeout`` is the limit of the entry. When it is over, the tool ends the entry with the
processes it started and exits with code 7; the session the entry started stays in the
storage of the application, with its turn not completed. The tool is back at the limit, or
a few seconds past it: the entry is waited for no longer than a grace of ten seconds, and
where it has not ended by then, since the system refused to end it, the run exits with code
9 and the entry may be running still. The entry is ended with its tree:
where ``os.name`` is ``nt`` it is put into a job of the system at its start and the job is
ended — where the system gives no job, the tree is followed from the entry, which misses a
process whose parent has ended — and elsewhere it starts a session of its own and its
process group is ended. A process that leaves the tree on purpose, one that starts a
session of its own or one that a service of the system starts for the entry, is not ended.
To the tool the entry has ended when its output is closed as well: an entry that ended but
left a process holding its output open is treated as not ended, and that process is ended
at the limit. A limit set by the launcher of this tool is another limit: when it ends the
tool first, the entry is not ended with it (it was observed to run its turn to the end),
and no report and no exit code of the tool comes out. The limit of the launcher is made
the longer one.

The entry is run with ``node`` from PATH, or with the program ``--runtime`` names. The
variables the application injects into a session are not passed on, so the run answers as
it would from another process. Nothing of the configuration or of the credentials of the
application is written, and no value of them is printed: the settings and the provider
configuration are read for the selection alone, and the session storage for the selection
a continued session stores, opened for reading alone. Into a pipe or a file the tool
writes UTF-8, whatever the locale of the system, a message about a wrong argument included;
into a terminal, the encoding of the terminal.

Exit codes:
    0  done
    2  the settings, the provider configuration or the file of the prompt cannot be read,
       or a file does not hold JSON
    3  no selection: the application holds none for the workspace, none globally and no
       configured default — a selection is required
    4  a wrong argument, or a timeout outside the supported range of seconds
    5  a new session was served by another provider or model than the selection, or a
       continued session by another model than the one stored in it
    6  the entry itself failed; its message is printed as it is
    7  the entry did not end in the seconds of --timeout and was ended with the processes it started
    8  the mode the application configured the session with is not the mode given
    9  the limit is over and the entry could not be ended: it may be running still
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

try:
    import sqlite3
except ImportError:  # a build of the interpreter without the module
    sqlite3 = None

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    PROCESS_TERMINATE = 0x0001
    PROCESS_SET_QUOTA = 0x0100

EXIT_UNREADABLE = 2
EXIT_NO_SELECTION = 3
EXIT_BAD_INPUT = 4
EXIT_OTHER_MODEL = 5
EXIT_ENTRY_FAILED = 6
EXIT_TIMED_OUT = 7
EXIT_OTHER_PERMISSION = 8
EXIT_NOT_ENDED = 9
MAX_TIMEOUT = 2147483  # greatest delay accepted by both platform clocks on the observed systems
GRACE = 10  # seconds past the limit for ending the entry, as far as the system lets it be ended
QUIET = 1  # seconds given to the threads which read the output of the entry to reach its end once the entry has ended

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
ENDED_WITH = {False: ("with the processes it started", "A process that left the tree on purpose may be running still."),
              True: ("with the processes that could be followed from it, since the system gave the run no job to hold them",
                     "A process that left the tree on purpose, or whose parent has ended, may be running still.")}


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


def reason(error):
    return getattr(error, "strerror", None) or error


def read_json(path, what):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except OSError as error:
        raise HeadlessError(EXIT_UNREADABLE, "the %s cannot be read: %s" % (what, reason(error)))
    except ValueError:
        raise HeadlessError(EXIT_UNREADABLE, "the %s does not hold JSON: %s" % (what, path))


def read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except (OSError, ValueError) as error:
        raise HeadlessError(EXIT_UNREADABLE, "the file of the prompt cannot be read: %s" % reason(error))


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
    except (sqlite3.Error, UnicodeEncodeError):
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
        except (OSError, UnicodeError):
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


KINDS = {type(None): "null", bool: "a boolean", int: "a number", float: "a number", list: "a list", dict: "an object"}


def session_of(document):
    """The identifier of the session as the entry names it, and what the entry printed in its place when that is not usable text.
    Nothing printed, or an empty text, names no session and nothing is named; anything else is."""
    value = document.get("sessionId")
    if isinstance(value, str) and value:
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return None, "text with a lone surrogate, " + json.dumps(value)[:80]
        return value, None
    if "sessionId" not in document or value == "":
        return None, None
    return None, KINDS.get(type(value), "a value of another kind") + ("" if value is None else ", " + json.dumps(value)[:80])


def job_of(pid):
    """A job of the system with the process of the entry in it, or None when the system gives none: the run then follows
    the tree from the entry at its end. Every handle made on the way is closed but the one of the job.

    The entry is asked for by its identifier, which is its own as long as it is not waited for; the handle the library
    keeps for it is not a documented interface. The job is given no limit: see the class which holds it."""
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    process = kernel32.OpenProcess(PROCESS_TERMINATE | PROCESS_SET_QUOTA, False, pid)
    if not process:
        kernel32.CloseHandle(job)
        return None
    try:
        given = kernel32.AssignProcessToJobObject(job, process)
    finally:
        kernel32.CloseHandle(process)
    if not given:
        kernel32.CloseHandle(job)
        return None
    return job


def follow(pid, seconds):
    """End the entry and the processes that can be followed from it, with the program of the system that ends a tree by
    its root; it reaches no process whose parent has ended. The program is given the seconds which remain of the grace.
    Nothing is raised: the entry is ended by the caller."""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=seconds)
    except (OSError, subprocess.TimeoutExpired):
        pass


def remaining(deadline):
    """The seconds which remain until a deadline of the monotonic clock, never less than zero."""
    return max(0.0, deadline - time.monotonic())


class Tree:
    """The entry with the processes it starts, held together from its start so that they are ended as one at the limit.

    Where ``os.name`` is ``nt`` the entry is put into a job of the system: what it starts joins the job, also a process
    whose parent has ended, and ending the job ends them all. The job is given no limit, so that a launcher which ends
    the tool does not end the entry with it, as before. Where the system gives no job, the tree is followed from the
    entry at the end. Elsewhere the entry starts a session of its own, and its process group is ended.
    """

    def __init__(self, process):
        self.process = process
        self.job = job_of(process.pid) if os.name == "nt" else None

    def followed(self):
        """Whether the processes of the entry can only be followed from it at the end, since the system gives no job."""
        return os.name == "nt" and self.job is None

    def end(self, deadline):
        """End the entry and the processes it started, and wait for the entry until the deadline; say whether it has ended.

        The tree is ended before the entry is waited for, so its identifier cannot have been given to another process
        meanwhile and nothing outside the tree is ended. What the system refuses raises nothing here: the entry itself
        is asked for after the tree in every case, and the wait for it is bounded, so that the tool comes back at its
        limit also where the entry cannot be ended — the caller is told, and nothing is assumed.
        """
        if os.name == "nt":
            if self.job is not None:
                kernel32.TerminateJobObject(self.job, 1)
            else:
                follow(self.process.pid, remaining(deadline))
        else:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except OSError:
                pass  # the group is gone, or a process in it cannot be ended: the entry itself is asked for below
        try:
            self.process.kill()
        except OSError:
            pass  # ended with its tree already, or refused: the wait below tells which
        try:
            self.process.wait(timeout=remaining(deadline))
        except subprocess.TimeoutExpired:
            return False
        return True

    def release(self):
        """Let go of the job once the run is over; the processes left in it are left as they are."""
        if self.job is not None:
            kernel32.CloseHandle(self.job)
            self.job = None


def let_go(process, deadline):
    """Close what the tool holds of the output of the entry once its tree was ended, as far as that can be done without
    waiting for a process which is running still.

    Where ``os.name`` is ``nt`` the output is read by threads of the library, which close it when they reach its end:
    they are given a moment for that, a second at most and never more than the grace leaves, and a thread still
    reading then — a process outside the tree holds the output — is left to end with the tool, since closing under it
    would wait for that process; where the entry itself was not ended they are not waited for at all. Elsewhere no
    thread reads the output, and the pipes are closed at once, whatever holds them.
    """
    if os.name != "nt":
        for pipe in (process.stdout, process.stderr):
            pipe.close()
    elif process.returncode is not None:
        try:
            process.communicate(timeout=min(remaining(deadline), QUIET))
        except subprocess.TimeoutExpired:
            pass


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
    if args.timeout > MAX_TIMEOUT:
        raise HeadlessError(EXIT_BAD_INPUT, "--timeout is %d: name no more than %d seconds, the greatest delay the platform clock accepts" % (args.timeout, MAX_TIMEOUT))
    if resumed:
        try:
            args.resume.encode("utf-8")
        except UnicodeEncodeError:
            raise HeadlessError(EXIT_BAD_INPUT, "--resume must be usable UTF-8")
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
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                   env=clean_environment(), cwd=cwd, start_new_session=os.name != "nt")
    except OSError as error:
        raise HeadlessError(EXIT_ENTRY_FAILED, "the entry cannot be started: %s" % (error.strerror or error))
    except UnicodeEncodeError:
        raise HeadlessError(EXIT_BAD_INPUT, "the command line must be usable UTF-8")
    except ValueError:
        raise HeadlessError(EXIT_BAD_INPUT, "the command line contains a null byte")
    tree = Tree(process)
    try:
        # the output is not read on after the limit: a process outside the tree may hold it, and the tool would wait for that process
        out, err = process.communicate(timeout=args.timeout)
    except subprocess.TimeoutExpired:
        # the grace is one budget for ending the entry and for letting go of its output: the tool is back at the limit, or a
        # few seconds past it where the system refuses, and never waits without an end
        deadline = time.monotonic() + GRACE
        ended = tree.end(deadline)
        let_go(process, deadline)
        if not ended:
            raise HeadlessError(EXIT_NOT_ENDED, "the entry did not end in %d seconds and could not be ended: it may be running still, and so may be the "
                                                 "processes it started. The session it started stays in the storage of the application, and its turn may go on." % args.timeout)
        how, left = ENDED_WITH[tree.followed()]
        raise HeadlessError(EXIT_TIMED_OUT, "the entry did not end in %d seconds and was ended %s. %s The session it started stays in the storage of the application "
                                             "with its turn not completed, where the application lists it; name more seconds with --timeout for a longer prompt."
                                             % (args.timeout, how, left))
    finally:
        tree.release()
    noise = [line for line in err.splitlines() if line.strip()]
    if process.returncode != 0:
        message = next((line for line in reversed(noise) if line.startswith("Error")), noise[-1] if noise else "(no message)")
        raise HeadlessError(EXIT_ENTRY_FAILED, "the entry ended with code %d: %s" % (process.returncode, message[:600]))
    document, response = parse_answer(out)
    session_id, invalid = session_of(document)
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
            "sessionId": session_id, "invalidSessionId": invalid, "served": served, "response": response, "noise": noise,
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
    invalid = result["invalidSessionId"]
    unnamed = "the session is not named as text: sessionId is %s" % invalid if invalid else "the entry named no session"
    if result["selection"]:
        print("Selection: %s (%s)" % (shown(result["selection"]), "stored in the session named with --resume; the entry named the session as %s" % invalid
                                      if continued and invalid else result["source"]))
    else:
        print("Selection: not exposed (%s); whether the session kept its selection is not known from the storage" % (result["stored"] or unnamed))
    if continued:
        if not result["current"]:
            print("Current:   %s" % result["currentSource"])
        elif stored is None:
            print("Current:   %s (%s); the stored selection is not exposed, so a difference is not known" % (shown(result["current"]), result["currentSource"]))
        else:
            same = same_selection(result["current"], stored)
            print("Current:   %s (%s)%s" % (shown(result["current"]), result["currentSource"], ", the same as the stored one" if same else
                                            "; it differs from the stored one, and the session keeps its own: the entry takes no model"))
    print("Session:   %s" % (result["sessionId"] or "(not named by the entry%s)" % (" as text: sessionId is %s" % invalid if invalid else "")))
    served = result["served"]
    if not served:
        print("Served by: %s; the model is not verified" % ("not looked up in the log of the application, since the session is not named as text" if invalid
                                                           else "not found in the log of the application"))
    elif not continued or not stored:
        print("Served by: %s/%s" % (served["providerId"], served["modelId"]))
    else:
        print("Served by: %s/%s, the selection stored in the session" % (served["providerId"], served["modelId"]))
    asked, recorded = result["permission"]["asked"], result["permission"]["recorded"]
    if recorded:
        print("Permission: asked %s; recorded %s, the mode the application configured the session with" % (asked, recorded))
    else:
        print("Permission: asked %s; %s, so the mode is not verified. %s" % (
            asked, "not looked up in the log of the application, since the session is not named as text" if invalid else "not recorded in the log of the application",
            TOOLS[tools][0].upper() + TOOLS[tools][1:]))
    print("Tools:     %s" % TOOLS[tools])
    print("Limit:     %d seconds for the entry" % result["timeoutSeconds"])
    print("Answer:")
    print(result["response"])


def command_line():
    """The command line of the tool."""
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
    return parser


def main(argv=None):
    # before the arguments are read: a message about a wrong argument follows the encoding rule like any other output
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8")
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    args = command_line().parse_args(argv)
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
