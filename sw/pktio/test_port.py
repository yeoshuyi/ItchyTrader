"""Tests of per-port raw frames and the TAP bridge, on the mock card.

Unix SEQPACKET socket pairs stand in for TAP devices: like a TAP file descriptor, each read or write
is one whole frame.
"""

from __future__ import annotations

import contextlib
import os
import select
import socket
import threading
from collections.abc import Iterator

import pytest

from sw.hal.mock_nic import MockNic
from sw.hal.nic import SLOT_BYTES, SLOTS, Nic
from sw.pktio import tap
from sw.pktio.port import FramePort
from sw.pktio.tap import TapBridge


def frame(n: int, length: int = 60) -> bytes:
    return n.to_bytes(4, "big") + bytes(length - 4)


def no_wait(seconds: float) -> None:
    pass


def test_send_all_waits_for_room_and_receive_count_for_frames() -> None:
    card = MockNic()
    card.hold_tx[0] = True
    port = FramePort(Nic(card), 0, sleep=lambda _: card.release_tx(0))
    frames = [frame(i) for i in range(SLOTS * 2 + 3)]
    port.send_all(frames)
    card.release_tx(0)
    assert [f.data for f in card.wire[0]] == frames
    assert port.stats.sent == len(frames)


def test_receive_count_collects_across_polls_and_times_out() -> None:
    card = MockNic()
    arrivals = iter(range(5))

    def one_more(_: float) -> None:
        card.arrive(0, frame(next(arrivals)))

    port = FramePort(Nic(card), 0, sleep=one_more)
    card.arrive(0, frame(100), bad=True)
    got = port.receive_count(4)
    assert [f.data for f in got] == [frame(100), frame(0), frame(1), frame(2)]
    assert port.stats.received == 4 and port.stats.received_bad == 1
    with pytest.raises(TimeoutError, match="0 of 1"):
        FramePort(Nic(MockNic()), 1, sleep=no_wait).receive_count(1, timeout=0)


def test_send_all_times_out_when_the_ring_stays_full() -> None:
    card = MockNic()
    card.hold_tx[1] = True
    port = FramePort(Nic(card), 1, sleep=no_wait)
    with pytest.raises(TimeoutError, match="5 frames not queued"):
        port.send_all([frame(i) for i in range(SLOTS + 5)], timeout=0)


@pytest.fixture
def pairs() -> Iterator[list[tuple[int, socket.socket]]]:
    """Per port: (the bridge's end as a bare fd, the kernel's end)."""
    out = []
    for _ in range(2):
        bridge_end, kernel_end = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        bridge_end.setblocking(False)
        kernel_end.settimeout(5)
        out.append((bridge_end.detach(), kernel_end))
    yield out
    for fd, kernel_end in out:
        kernel_end.close()
        with contextlib.suppress(OSError):  # main() may have closed it
            os.close(fd)


def test_frames_cross_the_bridge_both_ways(pairs: list[tuple[int, socket.socket]]) -> None:
    card = MockNic()
    card.cable = {0: 1, 1: 0}
    nic = Nic(card)
    bridges = [TapBridge(FramePort(nic, p), pairs[p][0]) for p in (0, 1)]
    sent = [frame(i, 60 + i) for i in range(10)]
    for f in sent:
        pairs[0][1].send(f)
    assert bridges[0].pump() == 10, "kernel to card"
    assert bridges[1].pump() == 10, "card to kernel"
    assert [pairs[1][1].recv(4096) for _ in sent] == sent
    assert bridges[0].stats.to_card == 10 and bridges[1].stats.to_host == 10


def test_the_bridge_drops_what_cannot_pass(
    pairs: list[tuple[int, socket.socket]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tap, "BACKLOG", 4)
    card = MockNic()
    bridge = TapBridge(FramePort(Nic(card), 0), pairs[0][0])
    kernel = pairs[0][1]

    card.arrive(0, frame(1), bad=True)
    kernel.send(bytes(SLOT_BYTES + 1))
    bridge.pump()
    assert bridge.stats.dropped_bad == 1 and bridge.stats.dropped_size == 1
    assert not select.select([kernel], [], [], 0)[0], "nothing reached the kernel"

    card.hold_tx[0] = True
    for i in range(SLOTS + 4 + 2):  # fills the ring, then the backlog, then two too many
        kernel.send(frame(i))
        bridge.pump()
    assert bridge.stats.to_card == SLOTS and bridge.stats.dropped_backlog == 2
    card.release_tx(0)
    bridge.pump()  # the backlog goes out
    sent = [f.data for f in card.wire[0]]
    assert sent == [frame(i) for i in range(SLOTS + 4)], "in order, the excess dropped"


def test_main_bridges_the_mock_card(pairs: list[tuple[int, socket.socket]]) -> None:
    stop = threading.Event()
    fds = {f"t{p}": pairs[p][0] for p in (0, 1)}
    worker = threading.Thread(target=tap.main, args=(["--mock", "--name", "t"], stop, fds.pop))
    worker.start()
    try:
        pairs[1][1].send(frame(7))
        assert pairs[0][1].recv(4096) == frame(7), "port 1 to port 0 through the cable"
    finally:
        stop.set()
        worker.join(timeout=5)
    assert not worker.is_alive()
