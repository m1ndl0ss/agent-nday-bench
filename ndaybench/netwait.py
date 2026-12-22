"""Outlive network drops and a sleeping laptop instead of failing.

A full run takes many hours on a personal machine. Wi-Fi drops, and Windows
puts an idle laptop into standby, which cuts the network and freezes the
processes. Neither is a reason to stop: the harness waits until the network
is back and goes on. Nothing that failed for such a reason is ever scored.
"""

from __future__ import annotations

import os
import socket
import time
from collections.abc import Callable

PROBE_HOSTS = ("github.com", "api.anthropic.com")
MAX_WAIT_SECONDS = 12 * 3600
POLL_SECONDS = 20


def network_up(hosts: tuple[str, ...] = PROBE_HOSTS) -> bool:
    """Can any of the hosts be resolved? A down link or DNS fails this within seconds."""
    for host in hosts:
        try:
            socket.getaddrinfo(host, 443)
            return True
        except OSError:
            continue
    return False


def pause(seconds: float) -> None:
    time.sleep(seconds)


def wait_for_network(
    max_wait: float = MAX_WAIT_SECONDS, poll: float = POLL_SECONDS, stop: Callable[[], bool] | None = None
) -> bool:
    """Block until the network is reachable. False if it stayed down for ``max_wait`` seconds.

    ``stop`` is asked before every poll; when it says yes the wait ends with False.
    """
    if network_up():
        return True
    print("network is down (host names cannot be resolved). Waiting for it to come back; Ctrl+C stops.", flush=True)
    waited = 0.0
    while waited < max_wait:
        if stop is not None and stop():
            return False
        pause(poll)
        waited += poll
        if network_up():
            print(f"network is back after about {max(1, round(waited / 60))} min; continuing", flush=True)
            pause(5)  # give the connection a moment to settle
            return True
    print(f"network still down after {max_wait / 3600:.0f} h", flush=True)
    return False


def keep_awake() -> bool:
    """Ask Windows not to sleep or blank the screen while this process runs. No effect elsewhere.

    On laptops with modern standby the network goes down when the screen
    turns off, so the display is kept on as well. Closing the lid or running
    on a nearly empty battery still suspends the machine.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes

        continuous, system_required, display_required = 0x80000000, 0x00000001, 0x00000002
        state = continuous | system_required | display_required
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(state)))
    except (AttributeError, OSError):
        return False
