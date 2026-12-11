# Two-port NIC over PCIe (top_nic_pcie): pins and the PCIe clocks, on top of the BSP board fragments
# and nic_core.xdc.
set_property -dict {PACKAGE_PIN B9  IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports led_hb]
set_property -dict {PACKAGE_PIN B12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[0]}]
set_property -dict {PACKAGE_PIN C12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[1]}]
set_property -dict {PACKAGE_PIN B11 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {led[0]}]
set_property -dict {PACKAGE_PIN C11 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {led[1]}]
set_property -dict {PACKAGE_PIN A10 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {led[2]}]
set_property -dict {PACKAGE_PIN B10 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {led[3]}]
set_false_path -to [get_ports {led_hb sfp_led[*] led[*]}]
set_false_path -from [get_ports {sfp_mod_abs[*] sfp_los[*] sfp_tx_fault[*]}]

# The XDMA's clocks, derived from the PCIe reference clock, include its AXI clock: the host clock of
# nic_core. They are unrelated to the system clock and to the transceivers' clocks; what crosses is
# synchronised (bsp_sync_bit, cdc_hold_bus) or Gray-coded and bounded in nic_core.xdc.
set gt_tx_clk  [get_clocks -of_objects [get_pins -hierarchical -filter {NAME =~ gt_i/* && REF_PIN_NAME == TXOUTCLK}]]
set gt_rx_clk0 [get_clocks -of_objects [get_pins -filter {REF_PIN_NAME == O} -of_objects [get_cells {gt_i/g_rx_userclk[0].*}]]]
set gt_rx_clk1 [get_clocks -of_objects [get_pins -filter {REF_PIN_NAME == O} -of_objects [get_cells {gt_i/g_rx_userclk[1].*}]]]
set_clock_groups -asynchronous \
    -group [get_clocks -include_generated_clocks pcie_refclk] \
    -group [get_clocks -include_generated_clocks clk_100m] \
    -group [get_clocks -include_generated_clocks [list $gt_tx_clk $gt_rx_clk0 $gt_rx_clk1]]
