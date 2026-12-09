# Build the bring-up bitstream (top_eth_ll) with the BSP's non-project flow.
#   vivado -mode batch -source scripts/build_eth_ll.tcl -tclargs <out_dir> [SYNC_STAGES]
# Besides the BSP reports, writes cdc.rpt and mtbf.rpt (synchroniser MTBF) to <out_dir>.

set root [file normalize [file join [file dirname [info script]] ..]]
source [file join $root bsp scripts tcl as02mc04_build.tcl]
set out  [file normalize [lindex $argv 0]]
set sync [expr {[llength $argv] > 1 ? [lindex $argv 1] : 2}]

set sources {}
foreach f [lsort [glob [file join $root rtl l0_eth *.sv]]] { lappend sources $f }
lappend sources [file join $root rtl board eth_ll_test_port.sv] [file join $root rtl board top_eth_ll.sv]
foreach m {bsp_sync_bit bsp_cdc_gray_count bsp_crc32_word bsp_eth_pkt_gen bsp_eth_pkt_check} {
    lappend sources [file join $root bsp lib rtl $m.sv]
}
lappend sources [file join $root bsp examples eth_sfp rtl eth_sfp_regs.sv]

bsp::build -top top_eth_ll \
    -generics [list SYNC_STAGES=$sync] \
    -sources $sources \
    -xdc {clk_sys clk_sfp_ref sfp_gt sfp_ctrl} \
    -extra_xdc [list [file join $root constraints eth_ll.xdc]] \
    -ips [list [file join $root bsp examples eth_sfp ip jtag_axi_0.tcl] [file join $root ip gt_sfp.tcl]] \
    -out $out

report_cdc -details -file [file join $out cdc.rpt]
report_synchronizer_mtbf -file [file join $out mtbf.rpt]
puts "ETH-LL-BUILD: done $out"
