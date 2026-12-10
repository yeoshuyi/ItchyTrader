# Bring-up design (top_eth_ll) constraints on top of the BSP board fragments.
set_property -dict {PACKAGE_PIN B9  IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports led_hb]
set_property -dict {PACKAGE_PIN B12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[0]}]
set_property -dict {PACKAGE_PIN C12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[1]}]
set_false_path -to [get_ports {led_hb sfp_led[*]}]
set_false_path -from [get_ports {sfp_mod_abs[*] sfp_los[*] sfp_tx_fault[*]}]

# The system clock, the shared transmit clock and each channel's recovered receive clock are
# unrelated. Static signals cross through bsp_sync_bit; counters and FIFO pointers are Gray-coded.
# The system clock is asynchronous to all transceiver clocks, and the two recovered clocks to each
# other. Between the transmit clock and a recovered clock, the receive clock crossing (eth_rx_cdc)
# also carries LUTRAM data that the read side uses as soon as the write pointer has crossed,
# possibly after a single synchroniser flop. Those paths must stay timed, and asynchronous clock
# groups would override any max delay on them, so every path between the two clocks is bounded to
# one period instead (as Xilinx's asynchronous FIFO does for its distributed RAM).
set gt_tx_clk  [get_clocks -of_objects [get_pins -hierarchical -filter {NAME =~ gt_i/* && REF_PIN_NAME == TXOUTCLK}]]
set gt_rx_clk0 [get_clocks -of_objects [get_pins -filter {REF_PIN_NAME == O} -of_objects [get_cells {gt_i/g_rx_userclk[0].*}]]]
set gt_rx_clk1 [get_clocks -of_objects [get_pins -filter {REF_PIN_NAME == O} -of_objects [get_cells {gt_i/g_rx_userclk[1].*}]]]
set_clock_groups -asynchronous \
    -group [get_clocks -include_generated_clocks clk_100m] \
    -group [get_clocks -include_generated_clocks [list $gt_tx_clk $gt_rx_clk0 $gt_rx_clk1]]
set_clock_groups -asynchronous -group $gt_rx_clk0 -group $gt_rx_clk1
set_max_delay -datapath_only -from $gt_rx_clk0 -to $gt_tx_clk 6.206
set_max_delay -datapath_only -from $gt_rx_clk1 -to $gt_tx_clk 6.206
set_max_delay -datapath_only -from $gt_tx_clk -to $gt_rx_clk0 6.206
set_max_delay -datapath_only -from $gt_tx_clk -to $gt_rx_clk1 6.206

# Gray-coded crossings: every bit of a pointer or counter within one 161 MHz period of the others.
# The receive FIFO's sources come from the synchroniser's fan-in, because synthesis may merge a
# pointer's Gray MSB with its binary MSB.
set_bus_skew -from [get_cells {g_port[0].cdc_tx/src_gray_reg[*]}]  -to [get_cells {g_port[0].cdc_tx/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[0].cdc_ok/src_gray_reg[*]}]  -to [get_cells {g_port[0].cdc_ok/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[0].cdc_bad/src_gray_reg[*]}] -to [get_cells {g_port[0].cdc_bad/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[0].cdc_seq/src_gray_reg[*]}] -to [get_cells {g_port[0].cdc_seq/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[1].cdc_tx/src_gray_reg[*]}]  -to [get_cells {g_port[1].cdc_tx/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[1].cdc_ok/src_gray_reg[*]}]  -to [get_cells {g_port[1].cdc_ok/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[1].cdc_bad/src_gray_reg[*]}] -to [get_cells {g_port[1].cdc_bad/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[1].cdc_seq/src_gray_reg[*]}] -to [get_cells {g_port[1].cdc_seq/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [all_fanin -startpoints_only -only_cells -flat [get_pins {g_port[0].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]/D}]] \
    -to [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]}] 5.0
set_bus_skew -from [all_fanin -startpoints_only -only_cells -flat [get_pins {g_port[0].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]/D}]] \
    -to [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]}] 5.0
set_bus_skew -from [all_fanin -startpoints_only -only_cells -flat [get_pins {g_port[1].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]/D}]] \
    -to [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]}] 5.0
set_bus_skew -from [all_fanin -startpoints_only -only_cells -flat [get_pins {g_port[1].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]/D}]] \
    -to [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]}] 5.0

# Settling time of the receive crossing's first synchroniser flops. With SYNC_STAGES = 1 each feeds
# the pointer logic directly, and its MTBF is signed off from the time left after that path
# (docs/latency_budget.md; the build computes it and fails below the requirement). Bounding the
# path to 3.2 ns keeps at least 3.0 ns of the 6.206 ns period for settling, whatever the placement;
# with two stages the path is one hop to the next flop and the bound costs nothing.
set_max_delay -from [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]}] 3.2
set_max_delay -from [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]}] 3.2
set_max_delay -from [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]}] 3.2
set_max_delay -from [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]}] 3.2

# The LUTRAM data of the receive clock crossing is read only after its write pointer has crossed
# through the Gray-coded synchroniser, and the path is bounded to one period above. Its readers
# are the deframer and, through the start-of-frame pulse, the latency probe.
create_waiver -type CDC -id {CDC-1} \
    -from [get_pins -hierarchical -filter {NAME =~ *cdc_i/mem_reg*/CLK}] \
    -to [get_pins -hierarchical -filter {NAME =~ *rx_i/deframe_i/* || NAME =~ *meter_i/probe_i/*}] \
    -description {FIFO data: read after its Gray pointer has crossed; max delay one period}
create_waiver -type CDC -id {CDC-13} \
    -from [get_pins -hierarchical -filter {NAME =~ *cdc_i/mem_reg*/CLK}] \
    -to [get_pins -hierarchical -filter {NAME =~ *meter_i/probe_i/*}] \
    -description {FIFO data: read after its Gray pointer has crossed; max delay one period}

# Each port's latency meter synchronises the probe controls on its own; the two meters need not
# see a change in the same cycle.
create_waiver -type CDC -id {CDC-11} \
    -from [get_pins -hierarchical -filter {NAME =~ regs_i/probe_ctrl_*_reg*/C}] \
    -to [get_pins -hierarchical -filter {NAME =~ *meter_i/ctrl_i/meta_reg*/D}] \
    -description {Independent per-port meters; no cycle agreement needed}
