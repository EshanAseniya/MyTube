from __future__ import annotations

import multiprocessing
import sys


def _main() -> int:
    multiprocessing.freeze_support()
    from backend.server import main

    return main()


if __name__ == "__main__":
    raise SystemExit(_main())
