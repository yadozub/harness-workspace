"""The quick start of the README runs as written.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLACE = re.compile(r"<[a-z-]+>")
SUITE = "-m unittest"


def readme():
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
        return handle.read()


def block(text, heading):
    """The lines of the first fenced block of shell commands under a heading."""
    rest = text.split(heading + "\n", 1)[1]
    start = rest.index("```sh\n") + len("```sh\n")
    return rest[start:rest.index("```", start)].strip().splitlines()


class QuickStart(unittest.TestCase):
    def test_the_quick_start_runs_as_written(self):
        places = {}
        with tempfile.TemporaryDirectory() as folder:
            places["workspace"] = os.path.join(folder, "a-space")
            places["project"] = os.path.join(folder, "a-project")
            places["id"] = "a-project"
            os.mkdir(places["project"])
            for line in block(readme(), "## Quick start"):
                if SUITE in line:
                    continue  # the suite itself, which this test is part of
                words = shlex.split(line)
                self.assertEqual(words[:2], ["python", "-I"], line)
                for position, word in enumerate(words):
                    for name in PLACE.findall(word):
                        key = name.strip("<>")
                        self.assertIn(key, places, "the quick start names a place this test does not fill in: %s" % name)
                        words[position] = words[position].replace(name, places[key])
                done = subprocess.run([sys.executable, "-I"] + words[2:], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(done.returncode, 0, "%s\n%s" % (line, done.stderr))

    def test_the_readme_tells_a_newcomer_the_standard_and_how_to_help(self):
        text = readme()
        for heading in ("## Community", "### The standard", "### How to help"):
            self.assertIn(heading + "\n", text)
        self.assertIn("docs/capability-matrix.md", text.split("### The standard", 1)[1].split("### How to help", 1)[0])


if __name__ == "__main__":
    unittest.main()
