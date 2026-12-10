"""Build and run a cocotb testbench with Verilator from pytest.

Each test file `tb/<layer>/test_<name>.py` holds its cocotb tests plus a pytest function that calls
`run()`. Every parameter set gets its own build directory, so pytest-xdist can run them in parallel.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from cocotb_tools.check_results import get_results
from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "rtl"
BSP_RTL = ROOT / "bsp" / "lib" / "rtl"
# Board tops instantiate Xilinx primitives and IP cores. Simulation and lint use port stubs: the
# BSP's for the primitives and the BSP's IP, ours for this repo's IP.
BSP_STUBS = ROOT / "bsp" / "lib" / "lint" / "xilinx_stubs.sv"
IP_STUBS = ROOT / "tb" / "stubs" / "ip_stubs.sv"
BOARD_STUBS = (BSP_STUBS, IP_STUBS)
LINT_CONFIG = RTL / "verilator.vlt"

# Packages are compiled first, in this order; any package not listed follows alphabetically.
PACKAGE_ORDER = ("pkt_pkg",)


def rtl_dirs() -> list[Path]:
    """Every directory under rtl/ that holds SystemVerilog, then the BSP library."""
    dirs = sorted({p.parent for p in RTL.rglob("*.sv")})
    return [*dirs, BSP_RTL]


def packages() -> list[Path]:
    """All *_pkg.sv files under rtl/, in compile order."""
    found = {p.stem: p for p in RTL.rglob("*_pkg.sv")}
    ordered = [found.pop(name) for name in PACKAGE_ORDER if name in found]
    return ordered + [found[name] for name in sorted(found)]


def find_module(name: str) -> Path:
    """The RTL file that defines module `name` (rtl/ first, then the BSP library)."""
    for base in (RTL, BSP_RTL):
        hits = sorted(base.rglob(f"{name}.sv"))
        if hits:
            return hits[0]
    raise FileNotFoundError(f"no {name}.sv under rtl/ or bsp/lib/rtl/")


def build_dir_for(toplevel: str, parameters: Mapping[str, object], tag: str = "") -> Path:
    """The build directory `run()` uses for this top level, parameter set and tag."""
    return _build_dir(toplevel, parameters, tag)


def _build_dir(toplevel: str, parameters: Mapping[str, object], tag: str) -> Path:
    key = repr(sorted(parameters.items())) + tag
    digest = hashlib.sha1(key.encode()).hexdigest()[:10]
    sim = os.environ.get("SIM", "verilator")
    return ROOT / "build" / "sim" / f"{toplevel}_{digest}_{sim}"


def run(
    toplevel: str,
    test_file: str,
    parameters: Mapping[str, object] | None = None,
    extra_sources: Sequence[Path] = (),
    tag: str = "",
    plusargs: Sequence[str] = (),
    test_filter: str | None = None,
) -> None:
    """Build `toplevel` with Verilator and run the cocotb tests in `test_file` against it.

    `test_file` is the caller's `__file__`. Other modules are found through `-y` on every RTL
    directory, so only the top level (plus any `extra_sources`) is passed explicitly; a top level
    generated outside rtl/ is passed as one of `extra_sources`. `tag` keeps
    builds apart when the same parameters run with different `plusargs`. `test_filter` is a regex
    on the cocotb test names, for files that hold tests for more than one top level. A run in which
    no cocotb test ran fails.
    """
    params = dict(parameters or {})
    test_path = Path(test_file).resolve()
    sources = [*packages(), *extra_sources]
    if not any(Path(s).stem == toplevel for s in extra_sources):
        sources.append(find_module(toplevel))
    build_args = [str(LINT_CONFIG), "-Wno-fatal", "--timing"]
    for d in rtl_dirs():
        build_args += ["-y", str(d)]
    waves = os.environ.get("WAVES", "0") == "1"
    build_dir = _build_dir(toplevel, params, tag)
    runner = get_runner(os.environ.get("SIM", "verilator"))
    runner.build(
        sources=[str(s) for s in sources],
        hdl_toplevel=toplevel,
        build_dir=build_dir,
        parameters=params,
        build_args=build_args,
        always=True,
        waves=waves,
    )
    results = runner.test(
        hdl_toplevel=toplevel,
        test_module=test_path.stem,
        test_dir=test_path.parent,
        build_dir=build_dir,
        waves=waves,
        results_xml=str(build_dir / "results.xml"),
        plusargs=list(plusargs),
        test_filter=test_filter,
        extra_env={"PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])},
    )
    # cocotb only warns when a filter leaves nothing to run; a renamed test must not pass quietly.
    ran, _ = get_results(Path(results))
    if ran == 0:
        which = f" matching {test_filter!r}" if test_filter else ""
        raise AssertionError(f"no cocotb test{which} ran from {test_path.name}")
