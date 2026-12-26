"""Checks the project must pass before it is published.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"__pycache__", ".git"}
TEXT_FILES = (".md", ".py", ".json", ".toml", ".txt")
IMPORT = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)")
ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
# a formal notice of somebody else's rights, not a sentence that names a licence
FOREIGN_NOTICE = re.compile("copyright \\(c\\)|\u00a9|SPDX-License-Identifier|licensed under|all rights reserved", re.IGNORECASE)
ABSOLUTE_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|/ho" + r"me/|/Users/)")


def project_files(*suffixes):
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
        for name in names:
            path = os.path.join(folder, name)
            if not suffixes or name.endswith(suffixes):
                yield path


def text_of(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def numbered_lines(text):
    return [(number, line) for number, line in enumerate(text.splitlines(), 1)]


class NoThirdParty(unittest.TestCase):
    """The choice of a permissive licence rests on this: the project brings no code of somebody else."""

    def test_every_import_is_the_standard_library_or_the_project(self):
        local = {os.path.splitext(name)[0] for folder in ("tools", "tests") for name in os.listdir(os.path.join(ROOT, folder))}
        foreign = {}
        for path in project_files(".py"):
            for _number, line in numbered_lines(text_of(path)):
                match = IMPORT.match(line)
                if match and match.group(1) not in sys.stdlib_module_names and match.group(1) not in local:
                    foreign.setdefault(match.group(1), set()).add(os.path.relpath(path, ROOT))
        self.assertEqual(foreign, {}, "a module from outside the project was imported")

    def test_no_file_carries_a_notice_of_somebody_elses_rights(self):
        found = {}
        for path in project_files(*TEXT_FILES):
            if os.path.abspath(path) == os.path.abspath(__file__):  # this file holds the search pattern itself
                continue
            for number, line in numbered_lines(text_of(path)):
                if FOREIGN_NOTICE.search(line):
                    found.setdefault(os.path.relpath(path, ROOT), []).append(number)
        self.assertEqual(found, {}, "a notice of third-party rights needs a decision before publication")


class NoPersonalPaths(unittest.TestCase):
    """The fixtures have their own check; this one covers the rest of the project."""

    def test_no_path_of_one_machine_outside_the_fixtures(self):
        found = {}
        for path in project_files(*TEXT_FILES):
            relative = os.path.relpath(path, ROOT)
            if relative.startswith("fixtures" + os.sep) or os.path.abspath(path) == os.path.abspath(__file__):
                continue
            for number, line in numbered_lines(text_of(path)):
                if ABSOLUTE_PATH.search(ADDRESS.sub("", line)):
                    found.setdefault(relative, []).append(number)
        self.assertEqual(found, {}, "a path of one machine is not reproducible elsewhere")


if __name__ == "__main__":
    unittest.main()
