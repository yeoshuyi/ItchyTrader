"""Model of the field taps (rtl/l2_pkt/byte_tap_field.sv): when a field armed at a given cycle
completes, or is missed, from the cycles its frame's blocks arrived."""

from __future__ import annotations


def outcome(blocks: list[tuple[int, int]], pos: int, width: int, arm: int) -> tuple[str, int]:
    """("valid" or "missed", the cycle it pulses) for a field of `width` bytes at frame index
    `pos`, armed in cycle `arm`; `blocks` are (arrival cycle, lane-0 index) of the blocks so far,
    in order, the field's frame last. Cycles are those whose stimulus the clock edge samples, so a
    pulse registered on the edge that closes cycle c shows as c + 1."""
    seen = [(c, i) for c, i in blocks if c <= arm]
    newest = seen[-1][1] if seen else None
    done = arm + 1
    for byte in range(pos, pos + width):
        cycle, _ = next((c, i) for c, i in reversed(blocks) if i <= byte < i + 8)
        if cycle > arm:
            done = max(done, cycle)
        elif newest is None or byte < newest - 8:
            return "missed", arm + 2
    return "valid", done + 1
