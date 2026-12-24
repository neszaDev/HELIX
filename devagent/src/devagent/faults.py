"""Crash-injection seam for recovery tests: DEVAGENT_FAULT=<point> kills the process there.

Unset in normal use. SIGKILL (not an exception) so no cleanup code runs: a real crash.
"""

from __future__ import annotations

import os
import signal


def fault_point(name: str) -> None:
    if os.environ.get("DEVAGENT_FAULT") == name:
        os.kill(os.getpid(), signal.SIGKILL)
