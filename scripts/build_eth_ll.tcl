# Build the bring-up bitstream (top_eth_ll) with the BSP's non-project flow.
#   vivado -mode batch -source scripts/build_eth_ll.tcl -tclargs <out_dir> [SYNC_STAGES] [GT_BYPASS]
# The defaults (SYNC_STAGES 1, GT_BYPASS 1) are the lowest-latency variant: a one-flop receive
# synchroniser and the transceiver TX and RX buffers bypassed. Besides the BSP reports,
# writes to <out_dir>: routed.dcp, cdc.rpt, mtbf.rpt (synchroniser MTBF) and settle.rpt.

set root [file normalize [file join [file dirname [info script]] ..]]
source [file join $root bsp scripts tcl as02mc04_build.tcl]
set out    [file normalize [lindex $argv 0]]
set sync   [expr {[llength $argv] > 1 ? [lindex $argv 1] : 1}]
set bypass [expr {[llength $argv] > 2 ? [lindex $argv 2] : 1}]

# Metastability settling time of every receive clock-crossing pointer bit: the time each
# synchroniser stage leaves of its clock period (its setup slack against the period, also where a
# max delay bounds the path more tightly), summed along the chain. report_synchronizer_mtbf uses
# the same quantity but only recognises chains of two or more flops, so a one-flop build is signed
# off from this report: it gives the MTBF of all the bits together and fails below the requirement.
# The constants are fitted to report_synchronizer_mtbf's rows for the 161 MHz domains of a
# two-flop build: resolution time constant 51.0 ps, T0 1.46e-13 s, every row within a factor of 74
# of the fit, which is applied against us. Each bit is taken to toggle at 80 M/s (the fastest
# pointer bit toggles at half the clock rate) and 0.05 ns is taken off every settling time.
set MTBF_REQUIRED_YEARS 1000
proc report_settle {file stages} {
    set tau 51.0e-12
    set t0 1.46e-13
    set worse 74.0
    set toggle 80e6
    set margin 0.05e-9
    set fh [open $file w]
    puts $fh [format "%-70s %-16s %s" "first synchroniser flop" "stage settle (ns)" "settle (ns)"]
    set cells [get_cells -hierarchical -filter {IS_SEQUENTIAL && NAME =~ *cdc_i/*_sync_reg*}]
    set rate 0.0
    set worst {}
    foreach cell [lsort $cells] {
        if {![regexp {^(.*_sync_reg)\[0\]\[(\d+)\]$} $cell -> base bit]} { continue }
        set settles {}
        for {set s 0} {$s < $stages} {incr s} {
            set stage [get_cells -hierarchical -filter "NAME == ${base}\[$s\]\[$bit\]"]
            set path [get_timing_paths -from $stage -setup -max_paths 1]
            set clock [get_property ENDPOINT_CLOCK $path]
            set period [get_property PERIOD [get_clocks $clock]]
            lappend settles [expr {[get_property SLACK $path] + $period - [get_property REQUIREMENT $path]}]
        }
        set total [expr [join $settles +]]
        set rate [expr {$rate + $worse * $t0 * (1e9 / $period) * $toggle * exp(-($total * 1e-9 - $margin) / $tau)}]
        if {$worst eq "" || $total < $worst} { set worst $total }
        puts $fh [format "%-70s %-16s %.3f" $cell [join [lmap x $settles {format %.3f $x}] ,] $total]
    }
    set years [expr {1.0 / $rate / (365.25 * 86400)}]
    puts $fh [format "worst settle %.3f ns; MTBF of all bits together %.2e years" $worst $years]
    close $fh
    puts [format "ETH-LL-BUILD: receive synchroniser worst settle %.3f ns, MTBF %.2e years" $worst $years]
    return $years
}

set sources {}
foreach f [lsort [glob [file join $root rtl l0_eth *.sv]]] { lappend sources $f }
foreach m {eth_ll_test_port gt_sfp_pair top_eth_ll} {
    lappend sources [file join $root rtl board $m.sv]
}
foreach m {csr_axil cdc_hold_bus lat_probe lat_stats lat_meter pkt_inject} {
    lappend sources [file join $root rtl l3_infra $m.sv]
}
lappend sources [file join $root rtl csr eth_ll_csr.sv]
foreach m {bsp_sync_bit bsp_cdc_gray_count bsp_crc32_word bsp_eth_pkt_gen bsp_eth_pkt_check} {
    lappend sources [file join $root bsp lib rtl $m.sv]
}
set gt_ip [file join $root ip [expr {$bypass ? "gt_sfp_byp.tcl" : "gt_sfp.tcl"}]]

bsp::build -top top_eth_ll \
    -generics [list SYNC_STAGES=$sync GT_BUFFER_BYPASS=$bypass] \
    -sources $sources \
    -xdc {clk_sys clk_sfp_ref sfp_gt sfp_ctrl} \
    -extra_xdc [list [file join $root constraints eth_ll.xdc]] \
    -ips [list [file join $root bsp examples eth_sfp ip jtag_axi_0.tcl] $gt_ip] \
    -out $out

# A bus-skew constraint that matches no path constrains nothing; treat it as a build error.
set fh [open [file join $out bus_skew.rpt]]
set skew [read $fh]
close $fh
if {[string first "No bus skew paths found" $skew] >= 0} {
    error "ETH-LL-BUILD: a set_bus_skew constraint matches no path (see bus_skew.rpt)"
}

write_checkpoint -force [file join $out routed.dcp]
report_cdc -details -file [file join $out cdc.rpt]
report_synchronizer_mtbf -file [file join $out mtbf.rpt]
set mtbf [report_settle [file join $out settle.rpt] $sync]
if {$mtbf < $MTBF_REQUIRED_YEARS} {
    error "ETH-LL-BUILD: receive synchroniser MTBF below $MTBF_REQUIRED_YEARS years (see settle.rpt)"
}
puts "ETH-LL-BUILD: done $out"
