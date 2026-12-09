# Bring-up design (top_eth_ll) constraints on top of the BSP board fragments.
set_property -dict {PACKAGE_PIN B9  IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports led_hb]
set_property -dict {PACKAGE_PIN B12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[0]}]
set_property -dict {PACKAGE_PIN C12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[1]}]
set_false_path -to [get_ports {led_hb sfp_led[*]}]
set_false_path -from [get_ports {sfp_mod_abs[*] sfp_los[*] sfp_tx_fault[*]}]

# The system clock, the shared transmit clock and each channel's recovered receive clock are
# unrelated. Static signals cross through bsp_sync_bit; counters and FIFO pointers are Gray-coded.
set gt_tx_clk  [get_clocks -of_objects [get_pins -hierarchical -filter {NAME =~ gt_i/* && REF_PIN_NAME == TXOUTCLK}]]
set gt_rx_clk0 [get_clocks -of_objects [get_pins -filter {REF_PIN_NAME == O} -of_objects [get_cells {gt_i/g_rx_userclk[0].*}]]]
set gt_rx_clk1 [get_clocks -of_objects [get_pins -filter {REF_PIN_NAME == O} -of_objects [get_cells {gt_i/g_rx_userclk[1].*}]]]
set_clock_groups -asynchronous \
    -group [get_clocks -include_generated_clocks clk_100m] \
    -group [get_clocks -include_generated_clocks $gt_tx_clk] \
    -group [get_clocks -include_generated_clocks $gt_rx_clk0] \
    -group [get_clocks -include_generated_clocks $gt_rx_clk1]

# Gray-coded crossings: every bit of a pointer or counter within one 161 MHz period of the others.
set_bus_skew -from [get_cells {g_port[0].cdc_tx/src_gray_reg[*]}]  -to [get_cells {g_port[0].cdc_tx/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[0].cdc_ok/src_gray_reg[*]}]  -to [get_cells {g_port[0].cdc_ok/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[0].cdc_bad/src_gray_reg[*]}] -to [get_cells {g_port[0].cdc_bad/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[0].cdc_seq/src_gray_reg[*]}] -to [get_cells {g_port[0].cdc_seq/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[1].cdc_tx/src_gray_reg[*]}]  -to [get_cells {g_port[1].cdc_tx/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[1].cdc_ok/src_gray_reg[*]}]  -to [get_cells {g_port[1].cdc_ok/dst_gray_meta_reg[*]}]  5.0
set_bus_skew -from [get_cells {g_port[1].cdc_bad/src_gray_reg[*]}] -to [get_cells {g_port[1].cdc_bad/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[1].cdc_seq/src_gray_reg[*]}] -to [get_cells {g_port[1].cdc_seq/dst_gray_meta_reg[*]}] 5.0
set_bus_skew -from [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/wr_gray_reg[*]}] -to [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]}] 5.0
set_bus_skew -from [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/rd_gray_reg[*]}] -to [get_cells {g_port[0].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]}] 5.0
set_bus_skew -from [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/wr_gray_reg[*]}] -to [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/rd_sync_reg[0][*]}] 5.0
set_bus_skew -from [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/rd_gray_reg[*]}] -to [get_cells {g_port[1].port_i/mac_i/rx_i/cdc_i/wr_sync_reg[0][*]}] 5.0
