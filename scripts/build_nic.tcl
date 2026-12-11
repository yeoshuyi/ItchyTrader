# Build the two-port NIC bitstream (top_nic) with the BSP's non-project flow.
#   vivado -mode batch -source scripts/build_nic.tcl -tclargs <out_dir> [SYNC_STAGES] [GT_BYPASS]
# Defaults as for the bring-up design: a one-flop receive synchroniser and the transceiver buffers
# bypassed. Besides the BSP reports, writes routed.dcp, cdc.rpt, mtbf.rpt and settle.rpt to
# <out_dir>, and fails if the sign-off checks do (scripts/signoff.tcl).

set root [file normalize [file join [file dirname [info script]] ..]]
source [file join $root bsp scripts tcl as02mc04_build.tcl]
source [file join $root scripts signoff.tcl]
set out    [file normalize [lindex $argv 0]]
set sync   [expr {[llength $argv] > 1 ? [lindex $argv 1] : 1}]
set bypass [expr {[llength $argv] > 2 ? [lindex $argv 2] : 1}]

# Packages first, then the modules.
set sources [list \
    [file join $root rtl l1_line line_pkg.sv] [file join $root rtl l1_host host_pkt_pkg.sv]]
foreach dir {l0_eth l1_line l1_host nic} {
    foreach f [lsort [glob [file join $root rtl $dir *.sv]]] {
        if {[lsearch $sources $f] < 0} { lappend sources $f }
    }
}
foreach m {gt_sfp_pair top_nic} {
    lappend sources [file join $root rtl board $m.sv]
}
foreach m {csr_axil cdc_hold_bus fifo_sync ram_dp ring_writer ring_reader ring_index_cdc ring_reset_bridge \
           axil_ring_port ts_counter} {
    lappend sources [file join $root rtl l3_infra $m.sv]
}
lappend sources [file join $root rtl csr nic_csr.sv]
foreach m {bsp_sync_bit bsp_cdc_gray_count bsp_crc32_word bsp_axil_demux} {
    lappend sources [file join $root bsp lib rtl $m.sv]
}
set gt_ip [file join $root ip [expr {$bypass ? "gt_sfp_byp.tcl" : "gt_sfp.tcl"}]]

bsp::build -top top_nic \
    -generics [list SYNC_STAGES=$sync GT_BUFFER_BYPASS=$bypass] \
    -sources $sources \
    -xdc {clk_sys clk_sfp_ref sfp_gt sfp_ctrl} \
    -extra_xdc [list [file join $root constraints nic.xdc]] \
    -ips [list [file join $root bsp examples eth_sfp ip jtag_axi_0.tcl] $gt_ip] \
    -out $out

signoff $out $sync NIC-BUILD
puts "NIC-BUILD: done $out"
