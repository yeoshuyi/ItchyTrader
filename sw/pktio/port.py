"""Raw Ethernet frames on one of the card's ports, through its host rings."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sw.hal.nic import SLOTS, Nic, RxFrame


@dataclass
class PortStats:
    sent: int = 0
    received: int = 0
    received_bad: int = 0


class FramePort:
    """One port of a `Nic`. Sending never blocks unless asked to; receiving returns what is there.

    `sleep` paces the waiting calls between polls. Over the simulator, pass one that does nothing:
    every poll is a bus access, which already lets simulated time pass.
    """

    def __init__(
        self,
        nic: Nic,
        port: int,
        poll_interval: float = 0.0005,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.nic = nic
        self.port = port
        self.poll_interval = poll_interval
        self.sleep = sleep
        self.stats = PortStats()

    def send(self, frames: Sequence[bytes], poison: bool = False) -> int:
        """Queue as many frames as the ring has room for; returns how many."""
        count = self.nic.send(self.port, frames, poison)
        self.stats.sent += count
        return count

    def send_all(self, frames: Sequence[bytes], timeout: float = 5.0) -> None:
        """Queue every frame, waiting for room when the ring is full."""
        deadline = time.monotonic() + timeout
        while frames:
            frames = frames[self.send(frames) :]
            if frames:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"port {self.port}: {len(frames)} frames not queued")
                self.sleep(self.poll_interval)

    def receive(self, limit: int = SLOTS) -> list[RxFrame]:
        frames = self.nic.receive(self.port, limit)
        self.stats.received += len(frames)
        self.stats.received_bad += sum(f.bad for f in frames)
        return frames

    def receive_count(self, count: int, timeout: float = 5.0) -> list[RxFrame]:
        """Exactly `count` frames, waiting for them to arrive."""
        deadline = time.monotonic() + timeout
        out: list[RxFrame] = []
        while len(out) < count:
            got = self.receive(count - len(out))
            out += got
            if not got and len(out) < count:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"port {self.port}: {len(out)} of {count} frames arrived")
                self.sleep(self.poll_interval)
        return out
