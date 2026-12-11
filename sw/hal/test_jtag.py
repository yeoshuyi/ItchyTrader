"""Tests of the JTAG backend with tclsh standing in for Vivado.

The BSP's real AXI helper runs on fake Vivado hw_axi commands: an AXI4-Lite master in front of a
word memory that answers DECERR from 0x120000 up, as the NIC's address map does. A fake board
opener accepts only the serial FAKE123.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sw.hal.csr import BusError
from sw.hal.jtag import BSP_TCL, RUN_WORDS, JtagBus, TclError, TclShell, tcl_word

pytestmark = pytest.mark.skipif(shutil.which("tclsh") is None, reason="needs tclsh")

FAKE_HW = r"""
namespace eval bsp {
    proc env_or {name default} {
        if {[info exists ::env($name)] && $::env($name) ne ""} { return $::env($name) }
        return $default
    }
    proc log {msg} { puts "BSP: $msg" }
    proc die {msg} { puts "BSP-ERROR: $msg"; exit 2 }
    proc open_board {} {
        if {[env_or JTAG_SERIAL ""] ne "FAKE123"} { die "no JTAG target with that serial" }
        log "opened the fake board"
        return fake_device
    }
    proc close_board {} { set ::closed 1 }
}

array set ::mem {}
set ::programmed {}
proc get_hw_axis {} { return {hw_axi_1} }
proc reset_hw_axi {m} {}
proc set_property {name value obj} {
    if {$name eq "PROGRAM.FILE"} { set ::programmed [list $value] }
}
proc program_hw_devices {dev} { lappend ::programmed programmed }
proc refresh_hw_device {dev} {}
proc get_property {name obj} {
    if {$name eq "PROTOCOL"} { return AXI4LITE }
    return [dict get $::txn($obj) data]
}
proc create_hw_axi_txn {args} {
    set name [lindex $args 1]
    set ::txn($name) [dict create master [lindex $args 2] {*}[lrange $args 3 end]]
    return $name
}
proc run_hw_axi {t} {
    set d $::txn($t)
    set addr [expr {"0x[dict get $d -address]"}]
    set n [dict get $d -len]
    if {$n != 1} { error "AXI4-Lite takes single beats" }
    if {$addr >= 0x120000} { error "ERROR: \[Labtools 27-2009\] AXI transaction failed: DECERR" }
    if {[dict get $d -type] eq "read"} {
        set v [expr {[info exists ::mem($addr)] ? $::mem($addr) : 0}]
        dict set ::txn($t) data [format %08x $v]
    } else {
        set ::mem($addr) [expr {"0x[dict get $d -data]"}]
    }
}
"""


@pytest.fixture
def bsp_tcl(tmp_path: Path) -> Path:
    (tmp_path / "as02mc04_hw.tcl").write_text(FAKE_HW)
    shutil.copy(BSP_TCL / "as02mc04_axi.tcl", tmp_path)
    return tmp_path


def open_bus(bsp_tcl: Path, **kwargs: object) -> JtagBus:
    return JtagBus.open(shell=TclShell(["tclsh"], timeout=20), bsp_tcl=bsp_tcl, **kwargs)  # type: ignore[arg-type]


def test_words_and_runs_go_through_the_bsp_helper(bsp_tcl: Path) -> None:
    with open_bus(bsp_tcl, serial="FAKE123") as bus:
        bus.write32(0x10, 0x12345678)
        assert bus.read32(0x10) == 0x12345678
        run = [0xC0DE0000 + i for i in range(RUN_WORDS + 5)]  # more than one command's worth
        bus.write_words(0x20000, run)
        assert bus.read_words(0x20000, len(run)) == run
        assert bus.read_words(0x20004, 2) == run[1:3], "word order within a run"
        assert bus.shell.eval("set ::mem([expr {0x20000 + 4 * 3}])") == str(run[3])
        assert bus.shell.eval("bsp::axi::use lite") == "hw_axi_1"


def test_an_error_response_raises_and_the_session_carries_on(bsp_tcl: Path) -> None:
    with open_bus(bsp_tcl, serial="FAKE123") as bus:
        with pytest.raises(BusError, match="DECERR"):
            bus.read32(9 * 0x20000)
        with pytest.raises(BusError, match="DECERR"):
            bus.write32(9 * 0x20000, 1)
        bus.write32(0x8, 7)
        assert bus.read32(0x8) == 7


def test_the_board_is_opened_only_on_the_named_cable(
    bsp_tcl: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("JTAG_SERIAL", raising=False)
    with pytest.raises(ValueError, match="JTAG cable"):
        JtagBus.open(bsp_tcl=bsp_tcl)
    with pytest.raises(TclError, match="BSP-ERROR: no JTAG target"):
        open_bus(bsp_tcl, serial="OTHER")
    monkeypatch.setenv("JTAG_SERIAL", "FAKE123")
    open_bus(bsp_tcl).close()


def test_a_bitstream_is_loaded_over_jtag(bsp_tcl: Path, tmp_path: Path) -> None:
    bit = tmp_path / "with space" / "top_nic.bit"
    bit.parent.mkdir()
    bit.write_bytes(b"\0")
    with open_bus(bsp_tcl, serial="FAKE123", bitstream=bit) as bus:
        assert bus.shell.eval("lindex $::programmed 0") == str(bit)
        assert bus.shell.eval("lindex $::programmed 1") == "programmed"
    with pytest.raises(FileNotFoundError):
        open_bus(bsp_tcl, serial="FAKE123", bitstream=tmp_path / "missing.bit")


def test_the_shell_returns_results_verbatim_and_keeps_other_output() -> None:
    shell = TclShell(["tclsh"], timeout=20)
    try:
        text = 'two\nlines\twith \\ and "quotes", {braces}, [brackets] and $dollar;'
        assert shell.eval(f"set x {tcl_word(text)}") == text
        assert shell.eval("puts chatter; expr {6 * 7}") == "42"
        assert "chatter" in shell.log
        with pytest.raises(TclError, match="invalid command name"):
            shell.eval("no_such_command")
        assert shell.eval("set x") == text, "state kept after an error"
        assert shell.eval("") == ""
    finally:
        shell.close()


def test_a_process_that_exits_is_reported() -> None:
    shell = TclShell(["tclsh"], timeout=20)
    with pytest.raises(TclError, match="exited"):
        shell.eval("puts {last words}; exit 3")
    with pytest.raises(TclError, match="last words"):
        shell.eval("set x 1")
