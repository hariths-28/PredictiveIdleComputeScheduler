import subprocess

import pytest

from idlegrid.agent import idle


@pytest.mark.parametrize(
    ("detector", "output", "seconds"),
    [
        (idle.mac_ioreg(), '  "HIDIdleTime" = 5250000000\n', 5.25),
        (idle.x11_xprintidle(), "61500\n", 61.5),
        (idle.gnome_mutter(), "(uint64 2500,)\n", 2.5),
        (idle.mac_ioreg(), "nothing useful", None),
    ],
)
def test_command_output(monkeypatch, detector, output, seconds):
    monkeypatch.setattr(idle, "_run", lambda command: output)
    assert detector.seconds_since_input() == seconds


@pytest.mark.parametrize(
    "error", [FileNotFoundError(), subprocess.TimeoutExpired("x", 1), subprocess.CalledProcessError(1, "x")]
)
def test_a_failed_reading_is_unknown_not_zero(monkeypatch, error):
    def fail(command):
        raise error

    monkeypatch.setattr(idle, "_run", fail)
    assert idle.SafeDetector(idle.x11_xprintidle()).seconds_since_input() is None


def test_windows_tick_counter_wraps():
    assert idle.ticks_between(1000, 4000) == 3000
    assert idle.ticks_between(0xFFFFFF00, 0x100) == 0x200


def test_wayland_never_uses_xprintidle(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert idle._candidates() == [idle.gnome_mutter]
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert idle._candidates() == [idle.x11_xprintidle, idle.gnome_mutter]


def test_the_first_method_that_works_wins(monkeypatch):
    class Works(idle.NoDetector):
        method, precision = "works", "PRECISE"

        def seconds_since_input(self):
            return 7.0

    monkeypatch.setattr(idle, "_candidates", lambda: [idle.NoDetector, Works])
    assert idle.get_idle_detector().method == "works"
    monkeypatch.setattr(idle, "_candidates", lambda: [idle.NoDetector])
    assert idle.get_idle_detector().precision == "NONE"
