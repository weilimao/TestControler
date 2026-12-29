"""Module entrypoint for `python -m tco`."""

from __future__ import annotations

import sys


def _run() -> int:
    from tco.cli.main import main

    return main()


if __name__ == "__main__":
    sys.exit(_run())
