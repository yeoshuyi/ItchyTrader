"""cocotb test of a register block generated at test time from a YAML with every access type.

The committed blocks only use some access types; this one has constants (one a parameter), rw
fields with resets, ro, w1c and wo fields, and register copies, all checked through AXI-Lite.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cocotb

from tb.lib.csr_check import check_block
from tb.runner import ROOT, run
from tools.csrgen import gen_sv
from tools.csrgen.model import load

YAML = ROOT / "tools" / "csrgen" / "testdata" / "access_types.yaml"


@cocotb.test()
async def every_register(dut: Any) -> None:
    await check_block(dut, load(YAML))


def test_csrgen_access_types(tmp_path: Path) -> None:
    block = load(YAML)
    source = tmp_path / f"{block.name}_csr.sv"
    source.write_text(gen_sv.generate(block, YAML.relative_to(ROOT).as_posix()))
    run(f"{block.name}_csr", __file__, extra_sources=[source])
