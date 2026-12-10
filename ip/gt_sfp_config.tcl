# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AS02MC04-BSP contributors
# Derived from AS02MC04-BSP examples/eth_sfp/ip/gt_sfp.tcl: 10GBASE-R only, kept here so the
# transceiver configuration can be tuned for latency.
#
# GTY transceiver wizard for both SFP cages, used as a raw PMA only (the BASE-R PCS is in
# rtl/l0_eth).
# Channel X0Y15 = SFP0, X0Y14 = SFP1; reference clock 156.25 MHz on MGTREFCLK0_227.
# 10.3125 Gb/s, 64-bit user and internal width, all user clocks 161.13 MHz.
# RX user clocks are built per channel in rtl/board/gt_sfp_pair.sv (each cage may face a different
# partner).
#
# gt_sfp_create <module> <bypass>: bypass = 1 removes the TX buffer and the RX elastic buffer. The
# TX side of both channels is then phase-aligned to the shared TX user clock (SFP0 is the master);
# each RX side is aligned on its own (single-lane mode), because the cages may face different
# partners and so run on different recovered clocks.
proc gt_sfp_create {module bypass} {
    create_ip -name gtwizard_ultrascale -vendor xilinx.com -library ip -module_name $module \
        -dir $::bsp_ip_dir -force
    set ip [get_ips $module]
    set_property CONFIG.preset {GTY-10GBASE-R} $ip
    set_property -dict [list \
        CONFIG.CHANNEL_ENABLE {X0Y15 X0Y14} \
        CONFIG.TX_MASTER_CHANNEL {X0Y15} CONFIG.RX_MASTER_CHANNEL {X0Y15} \
        CONFIG.TX_DATA_ENCODING {RAW} CONFIG.RX_DATA_DECODING {RAW} \
        CONFIG.TX_USER_DATA_WIDTH {64} CONFIG.TX_INT_DATA_WIDTH {64} \
        CONFIG.RX_USER_DATA_WIDTH {64} CONFIG.RX_INT_DATA_WIDTH {64} \
        CONFIG.TX_REFCLK_SOURCE {X0Y15 clk0 X0Y14 clk0} \
        CONFIG.RX_REFCLK_SOURCE {X0Y15 clk0 X0Y14 clk0} \
        CONFIG.LOCATE_TX_USER_CLOCKING {CORE} CONFIG.LOCATE_RX_USER_CLOCKING {EXAMPLE_DESIGN} \
        CONFIG.ENABLE_OPTIONAL_PORTS {loopback_in rxpolarity_in txpolarity_in qpll0lock_out} \
    ] $ip
    if {$bypass} {
        set_property -dict [list \
            CONFIG.TX_BUFFER_MODE {0} CONFIG.RX_BUFFER_MODE {0} \
            CONFIG.RX_BUFFER_BYPASS_MODE {SINGLE} \
        ] $ip
    }
    # The free-running clock is the 100 MHz system clock; the reset controller's timers count it.
    # Changing the buffer modes re-derives this setting (to the user clock rate), so set it last.
    set_property CONFIG.FREERUN_FREQUENCY {100} $ip
    set freerun [get_property CONFIG.FREERUN_FREQUENCY $ip]
    if {$freerun != 100} {
        error "gt_sfp_create $module: FREERUN_FREQUENCY is $freerun, not 100"
    }
}
