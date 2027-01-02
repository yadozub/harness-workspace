#!/usr/bin/env python3
"""Build the self-contained workspace skill package atomically.

The standard library only::

    python -I tools/package_workspace_kit.py [--out <dir>] [--zip <file>]

The build is written in a staging directory and replaces the previous package
only after every required source has been read. Text files are normalized to
LF, and the ZIP uses stable metadata and no compression, so identical sources
produce identical bytes on both observed systems.
"""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import uuid
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = ("workspace.py", "status.py", "session.py", "handoff.py", "hook.py")
TREES = ("templates", "skills")
SKIP_DIRS = {"__pycache__", ".git", "secrets", "credentials", "node_modules", "dist", "build"}
TEXT_SUFFIXES = (".md", ".py", ".txt", ".json", ".toml", ".yml", ".yaml")
SECRET_NAMES = {".env", ".env.local", ".env.production", ".env.development", ".env.test", "server.token"}
SECRET_SUFFIXES = (".key", ".pem", ".p12", ".pfx", ".kdb", ".jks", ".keystore")
EXIT_BAD_INPUT = 4


def digest(path):
    value = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def copy(relative):
    source = os.path.join(ROOT, relative)
    if not os.path.isfile(source):
        raise RuntimeError("missing package source: " + relative)
    return source


def secret_file(name):
    return name in SECRET_NAMES or name.lower().endswith(SECRET_SUFFIXES)


def files():
    result = ["packaging/workspace-kit/SKILL.md", "LICENSE"]
    result += ["tools/" + name for name in TOOLS]
    for folder in TREES:
        for current, dirs, names in os.walk(os.path.join(ROOT, folder)):
            dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
            for name in sorted(names):
                if not name.endswith(TEXT_SUFFIXES) or secret_file(name):
                    continue
                result.append(os.path.relpath(os.path.join(current, name), ROOT).replace(os.sep, "/"))
    return sorted(result)


def target(relative):
    return "SKILL.md" if relative == "packaging/workspace-kit/SKILL.md" else relative


def write_normalized(source, target):
    with open(source, "rb") as handle:
        data = handle.read()
    if target.endswith(TEXT_SUFFIXES):
        data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    with open(target, "wb") as handle:
        handle.write(data)


def replace_output(staging, output):
    backup = output + ".old-" + uuid.uuid4().hex if os.path.exists(output) else None
    try:
        if backup:
            os.replace(output, backup)
        os.replace(staging, output)
    except Exception:
        if backup and os.path.exists(backup):
            if os.path.exists(output):
                shutil.rmtree(output)
            os.replace(backup, output)
        elif os.path.exists(output):
            shutil.rmtree(output)
        raise
    return backup


def build(output, archive):
    os.makedirs(os.path.dirname(output), exist_ok=True)
    os.makedirs(os.path.dirname(archive), exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".workspace-kit-", dir=os.path.dirname(output))
    temporary_archive = tempfile.mkdtemp(prefix=".workspace-kit-zip-", dir=os.path.dirname(archive))
    backup = None
    replacement_started = False
    completed = False
    try:
        relative_files = files()
        for relative in relative_files:
            destination = os.path.join(staging, target(relative))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            write_normalized(copy(relative), destination)
        archive_path = os.path.join(temporary_archive, "workspace-kit.zip")
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as package:
            for relative in relative_files:
                name = target(relative)
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 0
                info.compress_type = zipfile.ZIP_STORED
                info.external_attr = 0o644 << 16
                with open(os.path.join(staging, name), "rb") as handle:
                    package.writestr(info, handle.read())
        backup = replace_output(staging, output)
        replacement_started = True
        os.replace(archive_path, archive)
        if backup:
            shutil.rmtree(backup)
        completed = True
        return {"files": len(relative_files), "bytes": os.path.getsize(archive), "sha256": digest(archive), "zip": os.path.abspath(archive)}
    finally:
        if os.path.exists(staging):
            shutil.rmtree(staging)
        if not completed and replacement_started:
            if backup and os.path.exists(backup):
                if os.path.exists(output):
                    shutil.rmtree(output)
                os.replace(backup, output)
            elif os.path.exists(output):
                shutil.rmtree(output)
        if os.path.exists(temporary_archive):
            shutil.rmtree(temporary_archive)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the self-contained workspace skill package.")
    parser.add_argument("--out", default=os.path.join(ROOT, "build", "workspace-kit"), help="output folder replaced after a complete build")
    parser.add_argument("--zip", dest="archive", default=os.path.join(ROOT, "build", "workspace-kit.zip"), help="ZIP file to create or replace")
    args = parser.parse_args(argv)
    try:
        result = build(os.path.abspath(args.out), os.path.abspath(args.archive))
    except (OSError, RuntimeError) as error:
        print("error: %s" % error, file=sys.stderr)
        return EXIT_BAD_INPUT
    print("Files: %d" % result["files"])
    print("Bytes: %d" % result["bytes"])
    print("SHA-256: %s" % result["sha256"])
    print("ZIP: %s" % result["zip"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
