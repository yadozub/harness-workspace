#!/usr/bin/env python3
"""Build the self-contained workspace skill package.

The standard library only::

    python -I tools/package_workspace_kit.py [--out <dir>] [--zip <file>]

The output folder must be absent or empty. The ZIP has stable timestamps and is
therefore byte-for-byte reproducible from the same sources.
"""

import argparse
import hashlib
import os
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = ("workspace.py", "status.py", "session.py", "handoff.py", "hook.py")
TREES = ("templates", "skills")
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


def files():
    result = ["packaging/workspace-kit/SKILL.md", "LICENSE"]
    result += ["tools/" + name for name in TOOLS]
    for folder in TREES:
        for current, dirs, names in os.walk(os.path.join(ROOT, folder)):
            dirs.sort()
            for name in sorted(names):
                result.append(os.path.relpath(os.path.join(current, name), ROOT).replace(os.sep, "/"))
    return sorted(result)


def build(output, archive):
    if os.path.exists(output) and (not os.path.isdir(output) or os.listdir(output)):
        raise RuntimeError("the output folder must be absent or empty")
    os.makedirs(output, exist_ok=True)
    relative_files = files()
    for relative in relative_files:
        target = os.path.join(output, "SKILL.md" if relative == "packaging/workspace-kit/SKILL.md" else relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(copy(relative), target)
    os.makedirs(os.path.dirname(archive), exist_ok=True)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for relative in relative_files:
            info = zipfile.ZipInfo("SKILL.md" if relative == "packaging/workspace-kit/SKILL.md" else relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(os.path.join(output, "SKILL.md" if relative == "packaging/workspace-kit/SKILL.md" else relative), "rb") as handle:
                package.writestr(info, handle.read())
    return {"files": len(relative_files), "bytes": os.path.getsize(archive), "sha256": digest(archive), "zip": os.path.abspath(archive)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the self-contained workspace skill package.")
    parser.add_argument("--out", default=os.path.join(ROOT, "build", "workspace-kit"), help="empty output folder for the package")
    parser.add_argument("--zip", dest="archive", default=os.path.join(ROOT, "build", "workspace-kit.zip"), help="ZIP file to create")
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
