# Sign-off steps shared by the builds that use the low-latency MAC/PCS, run after bsp::build:
#   signoff <out_dir> <SYNC_STAGES> <tag>
# Fails the build if a set_bus_skew constraint matches no path or the receive synchroniser MTBF
# is below the requirement; writes routed.dcp, cdc.rpt, mtbf.rpt and settle.rpt to <out_dir>. Log
# lines start with <tag> (the Makefile shows those).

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
proc report_settle {file stages tag} {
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
    puts [format "%s: receive synchroniser worst settle %.3f ns, MTBF %.2e years" $tag $worst $years]
    return $years
}

proc signoff {out sync tag} {
    global MTBF_REQUIRED_YEARS
    # A bus-skew constraint that matches no path constrains nothing; treat it as a build error.
    set fh [open [file join $out bus_skew.rpt]]
    set skew [read $fh]
    close $fh
    if {[string first "No bus skew paths found" $skew] >= 0} {
        error "$tag: a set_bus_skew constraint matches no path (see bus_skew.rpt)"
    }
    write_checkpoint -force [file join $out routed.dcp]
    report_cdc -details -file [file join $out cdc.rpt]
    report_synchronizer_mtbf -file [file join $out mtbf.rpt]
    set mtbf [report_settle [file join $out settle.rpt] $sync $tag]
    if {$mtbf < $MTBF_REQUIRED_YEARS} {
        error "$tag: receive synchroniser MTBF below $MTBF_REQUIRED_YEARS years (see settle.rpt)"
    }
}
