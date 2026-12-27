"""Holding the time a test may take."""

import signal
from contextlib import contextmanager

import pytest

SIZE = 100_000  # characters: read once a matter of milliseconds
ENOUGH = 15  # seconds, for a machine much slower than ours


@contextmanager
def in_time(enough: int = ENOUGH):
    """Stops what takes longer. (Python looks for signals in the middle of
    a regular expression too.)"""

    def stop(*_):
        pytest.fail(f"Not done after {enough} s")

    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(enough)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
