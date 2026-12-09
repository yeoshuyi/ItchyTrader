# Loop latency of the low-latency MAC/PCS on the board, in transceiver near-end PMA loopback:
#   vivado -mode batch -source tests/hw/eth_ll_latency.tcl -tclargs <top_eth_ll.bit>
# Each cage times its own frames from the start block leaving its MAC to the start block arriving
# out of its receive clock crossing: transmit gearbox, both transceiver directions, receive
# gearbox, block lock and clock crossing. The phase between the transmit clock and the recovered
# clock is new after every transceiver reset, so the test resets RESETS times (default 20) and
# runs minimum-size frames for ETH_SECONDS (default 0.5) each time.
# PASS: every run times every frame (as many samples as good frames, no unmatched start or end,
# none beyond the histogram). Register offsets come from the generated register map.
# The bitstream is loaded over JTAG (volatile); the configuration flash is never touched.

set root [file normalize [file join [file dirname [info script]] .. ..]]
source [file join $root bsp scripts tcl as02mc04_hw.tcl]
source [file join $root bsp scripts tcl as02mc04_axi.tcl]

if {[llength $argv] != 1} { bsp::die "usage: -tclargs <top_eth_ll.bit>" }
set bit [file normalize [lindex $argv 0]]
if {![file exists $bit]} { bsp::die "no bitstream at $bit: run make eth-ll-bit first" }
set resets  [bsp::env_or RESETS 20]
set seconds [bsp::env_or ETH_SECONDS 0.5]
set period_ns 6.206

# Register map from csr/eth_ll.yaml, through the generated Python map.
set py [file join $root .venv bin python]
set dump {
from sw.hal.regmaps.eth_ll import BLOCK
for r in BLOCK.registers:
    print("reg", r.name, r.offset, r.stride)
    for f in r.fields:
        print("field", r.name + "." + f.name, f.lsb, f.width)
}
set REG [dict create]
set FIELD [dict create]
# Vivado points PYTHONHOME at its own Python, which the project's interpreter must not use.
foreach line [split [exec env -u PYTHONHOME PYTHONPATH=$root $py -c $dump 2>@1] "\n"] {
    lassign $line kind name a b
    if {$kind eq "reg"} { dict set REG $name [list $a $b] }
    if {$kind eq "field"} { dict set FIELD $name [list $a $b] }
}

proc addr {name {i 0}} {
    lassign [dict get $::REG $name] offset stride
    return [expr {$offset + $i * $stride}]
}
proc rd {name {i 0}} { return [lindex [bsp::axi::read [addr $name $i]] 0] }
proc wr {name value {i 0}} { bsp::axi::write [addr $name $i] [list $value] }
proc fval {name value} {
    lassign [dict get $::FIELD $name] lsb width
    return [expr {($value & ((1 << $width) - 1)) << $lsb}]
}
proc fget {name word} {
    lassign [dict get $::FIELD $name] lsb width
    return [expr {($word >> $lsb) & ((1 << $width) - 1)}]
}

set failures {}
proc check {name ok detail} {
    upvar #0 failures failures
    puts [format "INFO: %-44s %s  %s" $name [expr {$ok ? "ok" : "FAIL"}] $detail]
    if {!$ok} { lappend failures $name }
}

set LOOPBACK [expr {[fval ctrl.sfp0_loopback 2] | [fval ctrl.sfp1_loopback 2]}]
set GEN_BOTH [fval ctrl.gen_enable 3]
set FROZEN   [fval probe_ctrl.freeze 1]
set CLEARING [expr {$FROZEN | [fval probe_ctrl.clear 1]}]

proc link_up {} {
    wr ctrl [expr {$::LOOPBACK | [fval ctrl.gt_reset 1]}]
    after 10
    wr ctrl $::LOOPBACK
    for {set i 0} {$i < 50} {incr i} {
        after 100
        set s [rd status]
        if {[fget status.tx_done $s] && [fget status.rx_done $s] && [fget status.block_lock $s] == 3} {
            return 1
        }
    }
    return 0
}

proc wait_cleared {} {
    for {set i 0} {$i < 100} {incr i} {
        if {![fget lat_status.busy [rd lat_status 0]] && ![fget lat_status.busy [rd lat_status 1]]} {
            return
        }
        after 1
    }
    bsp::die "latency statistics never finished clearing"
}

set dev [bsp::open_board]
set_property PROGRAM.FILE $bit $dev
set_property PROBES.FILE {} $dev
set_property FULL_PROBES.FILE {} $dev
program_hw_devices $dev
refresh_hw_device $dev
bsp::axi::use

set example [rd example]
check "register block identity and version" \
    [expr {[rd id] == 0x41533032 && [rd version] == 0x00030000}] \
    [format "EXAMPLE=0x%08x (transceiver buffers %s)" $example \
        [expr {$example == 0x45313042 ? "bypassed" : "used"}]]
wr frame_len 60

# hist(p) is a dict: latency in cycles -> samples, over all runs.
set hist [list [dict create] [dict create]]
set run_mins [list {} {}]
for {set r 1} {$r <= $resets} {incr r} {
    wr probe_ctrl $CLEARING
    if {![link_up]} {
        check "run $r: link up" 0 [format "STATUS=0x%08x" [rd status]]
        continue
    }
    wr probe_ctrl $FROZEN
    wait_cleared
    wr probe_ctrl 0
    set ok_before [list [rd rx_ok 0] [rd rx_ok 1]]
    wr ctrl [expr {$LOOPBACK | $GEN_BOTH}]
    after [expr {int($seconds * 1000)}]
    wr ctrl $LOOPBACK
    after 50
    wr probe_ctrl $FROZEN
    after 5
    foreach p {0 1} {
        set count [rd lat_count $p]
        set lo [rd lat_min $p]
        set hi [rd lat_max $p]
        set ok [expr {([rd rx_ok $p] - [lindex $ok_before $p]) & 0xFFFFFFFF}]
        set unmatched [fget lat_status.unmatched [rd lat_status $p]]
        set good [expr {$count > 0 && $count == $ok && !$unmatched && $hi < 255}]
        if {!$good} {
            check "run $r SFP$p: every frame timed" 0 \
                "samples=$count frames=$ok unmatched=$unmatched min=$lo max=$hi"
            continue
        }
        lset run_mins $p end+1 $lo
        set h [lindex $hist $p]
        for {set b $lo} {$b <= $hi} {incr b} {
            wr probe_ctrl [expr {$FROZEN | [fval probe_ctrl.bin_sel $b]}]
            after 1
            set n [rd lat_bin $p]
            if {$n} { dict incr h $b $n }
        }
        lset hist $p $h
    }
}
wr probe_ctrl 0
wr ctrl 0
bsp::close_board

foreach p {0 1} {
    set h [lindex $hist $p]
    set total 0
    set weighted 0
    set parts {}
    foreach b [lsort -integer [dict keys $h]] {
        set n [dict get $h $b]
        incr total $n
        set weighted [expr {$weighted + $b * $n}]
        lappend parts "$b:$n"
    }
    if {$total == 0} {
        check "SFP$p loop latency measured" 0 "no samples"
        continue
    }
    set keys [lsort -integer [dict keys $h]]
    set mean [expr {double($weighted) / $total}]
    check "SFP$p loop latency measured" 1 [format \
        "%d samples, %d runs; cycles min %d mean %.3f max %d (%.1f / %.1f / %.1f ns)" \
        $total [llength [lindex $run_mins $p]] [lindex $keys 0] $mean [lindex $keys end] \
        [expr {[lindex $keys 0] * $period_ns}] [expr {$mean * $period_ns}] \
        [expr {[lindex $keys end] * $period_ns}]]
    puts "INFO: SFP$p histogram (cycles:samples) [join $parts { }]"
    puts "INFO: SFP$p per-run minimum [lsort -integer [lindex $run_mins $p]]"
}
if {[llength $failures]} {
    foreach f $failures { puts "FAIL: $f" }
    exit 1
}
puts "PASS: eth_ll_latency"
