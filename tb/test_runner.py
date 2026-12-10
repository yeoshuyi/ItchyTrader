"""Tests of the cocotb runner itself."""

from __future__ import annotations

import pytest

from tb.runner import ROOT, run

# Any existing testbench will do; the filter below matches none of its tests.
TS_COUNTER_TEST = ROOT / "tb" / "l3_infra" / "test_ts_counter.py"


def test_a_filter_that_matches_no_test_fails() -> None:
    with pytest.raises(AssertionError, match="no cocotb test"):
        run(
            "ts_counter",
            str(TS_COUNTER_TEST),
            tag="no-match",
            test_filter="no_such_test",
        )
