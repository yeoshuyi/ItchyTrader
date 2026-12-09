# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AS02MC04-BSP contributors
# Derived from AS02MC04-BSP examples/eth_sfp/ip/gt_sfp.tcl: 10GBASE-R only, kept here so the
# transceiver configuration can be tuned for latency.
#
# GTY transceiver wizard for both SFP cages, used as a raw PMA only (the BASE-R PCS is in rtl/l0_eth).
# Channel X0Y15 = SFP0, X0Y14 = SFP1; reference clock 156.25 MHz on MGTREFCLK0_227.
# 10.3125 Gb/s, 64-bit user and internal width, all user clocks 161.13 MHz.
# RX user clocks are built per channel in the top level (each cage may face a different partner).
create_ip -name gtwizard_ultrascale -vendor xilinx.com -library ip -module_name gt_sfp -dir $::bsp_ip_dir -force
set ip [get_ips gt_sfp]
set_property CONFIG.preset {GTY-10GBASE-R} $ip
set_property -dict [list \
    CONFIG.CHANNEL_ENABLE {X0Y15 X0Y14} \
    CONFIG.TX_MASTER_CHANNEL {X0Y15} CONFIG.RX_MASTER_CHANNEL {X0Y15} \
    CONFIG.TX_DATA_ENCODING {RAW} CONFIG.RX_DATA_DECODING {RAW} \
    CONFIG.TX_USER_DATA_WIDTH {64} CONFIG.TX_INT_DATA_WIDTH {64} \
    CONFIG.RX_USER_DATA_WIDTH {64} CONFIG.RX_INT_DATA_WIDTH {64} \
    CONFIG.TX_REFCLK_SOURCE {X0Y15 clk0 X0Y14 clk0} CONFIG.RX_REFCLK_SOURCE {X0Y15 clk0 X0Y14 clk0} \
    CONFIG.FREERUN_FREQUENCY {100} \
    CONFIG.LOCATE_TX_USER_CLOCKING {CORE} CONFIG.LOCATE_RX_USER_CLOCKING {EXAMPLE_DESIGN} \
    CONFIG.ENABLE_OPTIONAL_PORTS {loopback_in rxpolarity_in txpolarity_in qpll0lock_out} \
] $ip
