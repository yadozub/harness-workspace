"""The project carries no names of products, vendors, models or roles.

See AGENTS.md. Technical identifiers are lowercase and stay; this check looks
for the capitalised forms that only prose uses, and for role words.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES = ["Ki" + "mi", "Z" + "Code", "G" + "LM", "Cl" + "aude", "Moon" + "shot", "An" + "thropic", "Open" + "AI", "Co" + "dex"]
ROLES = [r"\bowner\b", r"\bowners\b", "владел", r"\breviewer\b"]
SKIP_DIRS = {"__pycache__", ".git"}
SUFFIXES = (".md", ".py", ".json", ".toml", ".txt")


def project_files():
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
        for name in files:
            path = os.path.join(folder, name)
            if name.endswith(SUFFIXES) and os.path.abspath(path) != os.path.abspath(__file__):
                yield path


class Impersonal(unittest.TestCase):
    def test_no_product_or_model_names_in_prose(self):
        found = {}
        for path in project_files():
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            hits = [word for word in NAMES if word in text]
            hits += [role for role in ROLES if re.search(role, text, re.IGNORECASE)]
            if hits:
                found[os.path.relpath(path, ROOT)] = hits
        self.assertEqual(found, {})


if __name__ == "__main__":
    unittest.main()
