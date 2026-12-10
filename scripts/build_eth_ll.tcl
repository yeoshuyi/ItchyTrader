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

source [file join $root scripts signoff.tcl]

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

signoff $out $sync ETH-LL-BUILD
puts "ETH-LL-BUILD: done $out"
