"""Running a parser of strangers' files in a process of its own.

The libraries that read PDFs are large C++ programs, and the one that unpacks
MOBI files trusts them in everything. A file that breaks one, or that never
ends, then costs a process and not the server.
"""

import os
import resource
import subprocess
import sys
from pathlib import Path

_MEMORY_LIMIT = 2 * 1024**3


def run_isolated(
    module: str, *args: str, timeout: float
) -> subprocess.CompletedProcess[bytes]:
    """``python -m module args…``. Raises subprocess.TimeoutExpired."""
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=Path(__file__).parents[2],
        # (Not our own environment: it holds the server's secrets.)
        env={"PATH": os.defpath, "LANG": "C.UTF-8"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def limit_resources(*, file_size: int | None = None) -> None:
    """Called by the module, before it reads the file. ``file_size`` is the
    most that a file it writes may have."""
    resource.setrlimit(resource.RLIMIT_AS, (_MEMORY_LIMIT, _MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if file_size is not None:
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_size, file_size))
