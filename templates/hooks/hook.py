#!/usr/bin/env python3
"""Run the reminder of this workspace from a path that does not move.

``init`` of the repository writes this file into a workspace as ``.agents/hooks/hook.py``, and
the rule of a hook in a harness names it. The line ``HOOK`` names the hook of the repository and
is written again by a later ``init`` when the repository moves. When the hook is not there, the
launcher ends at once and prints nothing, so that a hook never blocks a session. Every argument
is passed on.
"""

import os
import runpy
import sys

HOOK = "HOOK_PATH"


def main():
    if not os.path.isfile(HOOK):
        return 0
    sys.argv[0] = HOOK
    runpy.run_path(HOOK, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
