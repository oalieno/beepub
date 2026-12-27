"""The count of wrong passwords (services/login_throttle.py). What it does
to people signing in: tests/integration/test_password_guessing.py."""

import uuid

import pytest

from app.models.user import User
from app.services import login_throttle
from app.services.login_throttle import (
    MAX_WRONG_PASSWORDS,
    WINDOW_SECONDS,
    count_for,
)


@pytest.fixture(autouse=True)
def _empty():
    login_throttle.forget_everything()
    yield
    login_throttle.forget_everything()


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1000.0

        def monotonic(self) -> float:
            return self.now

    clock = Clock()
    monkeypatch.setattr(login_throttle, "time", clock)
    return clock


def _user(name: str = "reader") -> User:
    return User(id=uuid.uuid4(), username=name, password_hash="a", kosync_key_hash="b")


def _use_up(count) -> None:
    for i in range(MAX_WRONG_PASSWORDS):
        count.record_wrong(f"guess-{i}")


def test_different_wrong_passwords_use_it_up():
    reader, other = _user(), _user("Reader")
    _use_up(count_for(reader, "reader"))
    assert count_for(reader, "reader").used_up()
    # Names are told apart by case: this is somebody else.
    assert not count_for(other, "Reader").used_up()
    assert not count_for(None, "READER").used_up()


def test_repeating_one_wrong_password_does_not():
    count = count_for(_user(), "reader")
    for _ in range(MAX_WRONG_PASSWORDS * 3):
        count.record_wrong("old-password")
    assert count.is_wrong("old-password")
    assert not count.used_up()


def test_it_runs_out(clock):
    reader = _user()
    _use_up(count_for(reader, "reader"))
    clock.now += WINDOW_SECONDS + 1
    assert not count_for(reader, "reader").used_up()
    assert not count_for(reader, "reader").is_wrong("guess-0")


def test_it_is_about_the_password_the_account_has():
    reader = _user()
    _use_up(count_for(reader, "reader"))
    reader.password_hash = "another"
    assert not count_for(reader, "reader").used_up()
    assert not count_for(reader, "reader").is_wrong("guess-0")


def test_a_device_counts_by_itself():
    reader = _user()
    _use_up(count_for(reader, "reader"))
    assert not count_for(reader, "reader", "phone").used_up()
    _use_up(count_for(reader, "reader", "phone"))
    assert count_for(reader, "reader", "phone").used_up()
    assert not count_for(reader, "reader", "browser").used_up()


def test_only_a_few_devices_do(clock, monkeypatch):
    monkeypatch.setattr(login_throttle, "_MAX_DEVICES", 2)
    reader = _user()
    strangers = count_for(reader, "reader")
    for device in ("one", "two"):
        count_for(reader, "reader", device).record_wrong("x")
    assert count_for(reader, "reader", "three") is strangers
    assert count_for(reader, "reader", "one") is not strangers
    # Until one of them has nothing against it any more.
    clock.now += WINDOW_SECONDS + 1
    assert count_for(reader, "reader", "three") is not strangers


def test_devices_that_guess_nothing_leave_nothing():
    reader = _user()
    for n in range(100):
        count_for(reader, "reader", f"device-{n}")
    assert len(login_throttle._accounts[reader.id].devices) == 1


def test_names_nobody_has_are_not_kept():
    name = "a" * 100_000 + "😀"
    count_for(None, name).record_wrong("password")
    assert count_for(None, name).is_wrong("password")
    assert all(len(key) == 64 for key in login_throttle._names)


def test_the_name_tried_longest_ago_makes_room_and_never_an_account(monkeypatch):
    monkeypatch.setattr(login_throttle, "_MAX_NAMES", 5)
    reader = _user()
    _use_up(count_for(reader, "reader"))
    count_for(None, "first").record_wrong("x")
    count_for(None, "second").record_wrong("x")
    for i in range(3):
        count_for(None, f"made-up-{i}").record_wrong("x")
    # Trying "first" again makes "second" the oldest.
    count_for(None, "first").record_wrong("y")
    count_for(None, "made-up-3").record_wrong("x")
    assert len(login_throttle._names) == 5
    assert count_for(None, "first").is_wrong("x")
    assert not count_for(None, "second").is_wrong("x")
    assert count_for(reader, "reader").used_up()


def test_names_whose_count_ran_out_are_let_go(clock):
    for i in range(50):
        count_for(None, f"name-{i}").record_wrong("x")
    clock.now += WINDOW_SECONDS + 1
    count_for(None, "later").record_wrong("x")
    assert len(login_throttle._names) == 1
