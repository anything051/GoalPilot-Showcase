"""Module entry point for ``python -m goalpilot.local_app``."""

from __future__ import annotations

from .server import main


if __name__ == "__main__":
    raise SystemExit(main())
