# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AS02MC04-BSP contributors
# Derived from AS02MC04-BSP tests/eth_sfp.tcl: 10GBASE-R only, for the top_eth_ll bring-up design.
#
# Hardware test of the low-latency MAC/PCS in transceiver near-end PMA loopback (no modules needed):
#   vivado -mode batch -source tests/hw/eth_ll.tcl -tclargs <top_eth_ll.bit>
#   * QPLL0 lock, transceiver reset done and BASE-R block lock on both ports
#   * for several frame lengths: every generated frame is received good, none bad, none lost
#   * the receive clock crossing never overflows (STATUS[19:18] stays 0)
#   * with the transceiver buffers bypassed ("E10B" build), TX and RX phase alignment completes
#     without error (STATUS[22:20] stays 0)
#   * negative control: with the RX polarity inverted, no good frames may arrive
# The bitstream is loaded over JTAG (volatile); the configuration flash is never touched.
# ETH_SECONDS sets the run time per frame length (default 3). Exit 0 = PASS, 1 = FAIL, 2 = setup.

set root [file normalize [file join [file dirname [info script]] .. ..]]
source [file join $root bsp scripts tcl as02mc04_hw.tcl]
source [file join $root bsp scripts tcl as02mc04_axi.tcl]

if {[llength $argv] != 1} { bsp::die "usage: -tclargs <top_eth_ll.bit>" }
set bit [file normalize [lindex $argv 0]]
if {![file exists $bit]} { bsp::die "no bitstream at $bit: run make eth-ll-bit first" }
set seconds [bsp::env_or ETH_SECONDS 3]

# Register map (bsp/examples/eth_sfp/rtl/eth_sfp_regs.sv) with EXAMPLE = "E10L" (transceiver
# buffers used) or "E10B" (bypassed).
set EXAMPLE_BUFFERED 0x4531304C
set EXAMPLE_BYPASSED 0x45313042
set REG_ID 0x00; set REG_EXAMPLE 0x08; set REG_CTRL 0x10; set REG_FRAME_LEN 0x14; set REG_STATUS 0x18
set LOOPBACK_NEAR_PMA [expr {(2 << 4) | (2 << 8)}]
set GT_RESET [expr {1 << 31}]
set RX_POLARITY_BOTH [expr {3 << 14}]
set GEN_BOTH 0x3
set LINK_UP 0x37
set OVERFLOW_SHIFT 18
set ALIGN_ERROR_SHIFT 20

proc rd {addr} { return [lindex [bsp::axi::read $addr] 0] }
proc wr {addr value} { bsp::axi::write $addr [list $value] }
proc counters {port} { return [bsp::axi::read [expr {0x20 + 0x10 * $port}] 4] }
proc overflow {} { return [expr {([rd $::REG_STATUS] >> $::OVERFLOW_SHIFT) & 0x3}] }
proc align_error {} { return [expr {([rd $::REG_STATUS] >> $::ALIGN_ERROR_SHIFT) & 0x7}] }

set failures {}
proc check {name ok detail} {
    upvar #0 failures failures
    puts [format "INFO: %-40s %s  %s" $name [expr {$ok ? "ok" : "FAIL"}] $detail]
    if {!$ok} { lappend failures $name }
}

# A transceiver reset also resets both ports, which clears the sticky overflow flags.
proc link_up {ctrl} {
    wr $::REG_CTRL [expr {$ctrl | $::GT_RESET}]
    after 10
    wr $::REG_CTRL $ctrl
    for {set i 0} {$i < 50} {incr i} {
        after 100
        set s [rd $::REG_STATUS]
        if {($s & $::LINK_UP) == $::LINK_UP} { return $s }
    }
    return [rd $::REG_STATUS]
}

# Runs the generators for $secs seconds and returns per-port {tx ok bad seq} deltas.
proc traffic {ctrl secs} {
    set before [list [counters 0] [counters 1]]
    wr $::REG_CTRL [expr {$ctrl | $::GEN_BOTH}]
    after [expr {int($secs * 1000)}]
    wr $::REG_CTRL $ctrl
    after 100
    set deltas {}
    foreach port {0 1} {
        set d {}
        foreach a [counters $port] b [lindex $before $port] { lappend d [expr {($a - $b) & 0xFFFFFFFF}] }
        lappend deltas $d
    }
    return $deltas
}

set dev [bsp::open_board]
set_property PROGRAM.FILE $bit $dev
set_property PROBES.FILE {} $dev
set_property FULL_PROBES.FILE {} $dev
program_hw_devices $dev
refresh_hw_device $dev
bsp::axi::use

set id [rd $REG_ID]
set example [rd $REG_EXAMPLE]
set bypassed [expr {$example == $EXAMPLE_BYPASSED}]
check "register block identity" \
    [expr {$id == 0x41533032 && ($example == $EXAMPLE_BUFFERED || $bypassed)}] \
    [format "ID=0x%08x EXAMPLE=0x%08x (transceiver buffers %s)" $id $example \
        [expr {$bypassed ? "bypassed" : "used"}]]

set status [link_up $LOOPBACK_NEAR_PMA]
check "QPLL0 lock, reset done" [expr {($status & 0x7) == 0x7}] [format "STATUS=0x%08x" $status]
check "block lock SFP0 / SFP1" [expr {($status & 0x30) == 0x30}] [format "lock=%d%d" \
    [expr {($status >> 4) & 1}] [expr {($status >> 5) & 1}]]
check "no clock-crossing overflow after reset" [expr {[overflow] == 0}] ""
if {$bypassed} {
    set err [align_error]
    check "buffer-bypass alignment after reset" [expr {$err == 0}] \
        [format "STATUS\[22:20\]=%d" $err]
}

foreach len {60 61 64 67 1514 9000} {
    wr $REG_FRAME_LEN $len
    foreach port {0 1} d [traffic $LOOPBACK_NEAR_PMA $seconds] {
        lassign $d tx ok bad seq
        set gbps [expr {$ok * ($len + 24) * 8 / ($seconds * 1e9)}]
        check "SFP$port $len-byte frames" [expr {$tx > 0 && $ok == $tx && $bad == 0 && $seq == 0}] \
            [format "tx=%d ok=%d bad=%d seq=%d (~%.2f Gb/s of frames)" $tx $ok $bad $seq $gbps]
    }
}
set ovf [overflow]
check "no clock-crossing overflow under traffic" [expr {$ovf == 0}] [format "STATUS\[19:18\]=%d" $ovf]
if {$bypassed} {
    set err [align_error]
    check "buffer-bypass alignment under traffic" [expr {$err == 0}] \
        [format "STATUS\[22:20\]=%d" $err]
}

# Negative control: inverted received bits must not produce good frames.
wr $REG_FRAME_LEN 1514
link_up [expr {$LOOPBACK_NEAR_PMA | $RX_POLARITY_BOTH}]
foreach port {0 1} d [traffic [expr {$LOOPBACK_NEAR_PMA | $RX_POLARITY_BOTH}] 1] {
    lassign $d tx ok bad seq
    check "SFP$port inverted RX polarity rejected" [expr {$tx > 0 && $ok == 0}] "tx=$tx ok=$ok bad=$bad"
}

wr $REG_CTRL 0
bsp::close_board
if {[llength $failures]} {
    foreach f $failures { puts "FAIL: $f" }
    exit 1
}
puts "PASS: eth_ll"
