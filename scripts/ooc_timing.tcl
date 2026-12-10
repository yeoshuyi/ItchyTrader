# Out-of-context synthesis, place and route of one module, to check its timing in isolation.
#   vivado -mode batch -source scripts/ooc_timing.tcl -tclargs <top> <out_dir> [clk_port ...]
# Every listed clock port gets the 161.13 MHz period. Inputs and outputs are constrained as if a
# register sat on the other side with INPUT_DELAY / OUTPUT_DELAY of routing, so paths through the
# ports are timed too. Writes timing.rpt and utilization.rpt to <out_dir>; prints
# "OOC: <top> WNS=<ns> TNS=<ns>" and fails if WNS is negative.

set top     [lindex $argv 0]
set out_dir [file normalize [lindex $argv 1]]
set clocks  [lrange $argv 2 end]
if {[llength $clocks] == 0} { set clocks {clk} }

set root    [file normalize [file join [file dirname [info script]] ..]]
set part    xcku3p-ffvb676-1-e
set period  6.206
set io_delay 1.0

file mkdir $out_dir
set_part $part
set pkgs [lsort [glob -nocomplain [file join $root rtl * *_pkg.sv]]]
set mods [lsort [glob -nocomplain [file join $root rtl * *.sv]]]
foreach f $pkgs { read_verilog -sv $f }
foreach f $mods { if {[lsearch $pkgs $f] < 0} { read_verilog -sv $f } }
foreach f [lsort [glob [file join $root bsp lib rtl *.sv]]] { read_verilog -sv $f }

synth_design -top $top -part $part -mode out_of_context -flatten_hierarchy rebuilt
foreach c $clocks {
    create_clock -name $c -period $period [get_ports $c]
}
# Several clocks are independent (recovered RX vs local TX); crossings are checked by report_cdc
# in the full build, not by setup timing here.
if {[llength $clocks] > 1} {
    set groups {}
    foreach c $clocks { lappend groups -group [get_clocks $c] }
    set_clock_groups -asynchronous {*}$groups
}
set first [lindex $clocks 0]
set data_in  [get_ports -filter {DIRECTION == IN} -quiet]
set data_out [get_ports -filter {DIRECTION == OUT} -quiet]
foreach c $clocks { set data_in [lsearch -all -inline -not -exact $data_in [get_ports $c]] }
if {[llength $data_in]}  { set_input_delay  -clock $first $io_delay $data_in }
if {[llength $data_out]} { set_output_delay -clock $first $io_delay $data_out }

opt_design
place_design
route_design
report_timing_summary -max_paths 10 -file [file join $out_dir timing.rpt]
report_utilization -file [file join $out_dir utilization.rpt]
set wns [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
set tns 0.0
foreach p [get_timing_paths -max_paths 1000 -setup] {
    set s [get_property SLACK $p]
    if {$s < 0} { set tns [expr {$tns + $s}] }
}
puts "OOC: $top WNS=$wns TNS=$tns"
if {$wns < 0} { error "OOC: $top misses timing at $period ns" }
