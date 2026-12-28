"""The tables of the documents keep one shape: every row holds as many cells as its heading.

Run from the project root:

    python -I -m unittest discover -s tests -v
"""

import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCUMENTS = ("README.md", "docs/architecture.md", "docs/capability-matrix.md")


def tables(text):
    """Yield the tables of a Markdown text, each as the list of its rows."""
    rows = []
    for line in text.splitlines() + [""]:
        if line.startswith("|"):
            rows.append(line)
        elif rows:
            yield rows
            rows = []


class Tables(unittest.TestCase):
    def test_every_row_of_a_table_has_as_many_cells_as_its_heading(self):
        for name in DOCUMENTS:
            with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
                for rows in tables(handle.read()):
                    cells = [len(row.split("|")) for row in rows]
                    self.assertEqual(len(set(cells)), 1, "%s, table starting %r: rows hold %s cells" % (name, rows[0][:40], cells))


if __name__ == "__main__":
    unittest.main()
