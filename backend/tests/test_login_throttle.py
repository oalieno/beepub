"""The count of wrong passwords (services/login_throttle.py)."""

import pytest

from app.services import login_throttle


@pytest.fixture(autouse=True)
def _fresh_table():
    login_throttle._wrong.clear()
    yield
    login_throttle._wrong.clear()


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1000.0

        def monotonic(self):
            return self.now

    clock = Clock()
    monkeypatch.setattr(login_throttle, "time", clock)
    return clock


def _lock(username: str) -> None:
    for i in range(login_throttle.MAX_WRONG_PASSWORDS):
        login_throttle.record_wrong(username, f"guess-{i}")


def test_ten_different_wrong_passwords_lock_an_account():
    _lock("Reader")
    assert login_throttle.locked("reader")
    assert login_throttle.refused("READER", "another")
    assert not login_throttle.locked("someone-else")


def test_one_wrong_password_repeated_does_not():
    for _ in range(50):
        login_throttle.record_wrong("reader", "old-password")
    assert login_throttle.refused("reader", "old-password")
    assert not login_throttle.refused("reader", "new-password")


def test_the_right_password_starts_the_count_again():
    _lock("reader")
    login_throttle.record_right("Reader")
    assert not login_throttle.locked("reader")


def test_the_count_runs_out(clock):
    _lock("reader")
    clock.now += login_throttle.WINDOW_SECONDS + 1
    assert not login_throttle.locked("reader")


def test_names_are_not_kept():
    name = "n" * 100_000
    login_throttle.record_wrong(name, "password")
    assert login_throttle.refused(name, "password")
    assert all(len(key) == 64 for key in login_throttle._wrong)


def test_a_full_table_loses_its_oldest_names_only(clock, monkeypatch):
    monkeypatch.setattr(login_throttle, "_MAX_ACCOUNTS", 5)
    _lock("first")
    _lock("second")
    for i in range(3):
        clock.now += 1
        login_throttle.record_wrong(f"made-up-{i}", "x")
    # Still being guessed at: no longer the oldest.
    login_throttle.record_wrong("first", "one-more")
    login_throttle.record_wrong("made-up-3", "x")
    assert len(login_throttle._wrong) == 5
    assert login_throttle.locked("first")
    assert not login_throttle.locked("second")
    assert login_throttle.refused("made-up-0", "x")


def test_names_whose_count_ran_out_are_let_go(clock):
    for i in range(20):
        login_throttle.record_wrong(f"name-{i}", "x")
    clock.now += login_throttle.WINDOW_SECONDS + 1
    login_throttle.record_wrong("later", "x")
    assert len(login_throttle._wrong) == 1
