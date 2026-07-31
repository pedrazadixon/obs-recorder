"""Entry point for obs-recorder.

This file is intentionally thin: it only configures the Python environment
and starts :class:`AppController`. The application logic lives in the
``obs_recorder`` package.
"""

from __future__ import annotations

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from obs_recorder.app import main


if __name__ == "__main__":
    main()
