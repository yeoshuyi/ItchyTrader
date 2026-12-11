# Two-port NIC over JTAG (top_nic): pins, on top of the BSP board fragments and nic_core.xdc.
set_property -dict {PACKAGE_PIN B9  IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports led_hb]
set_property -dict {PACKAGE_PIN B12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[0]}]
set_property -dict {PACKAGE_PIN C12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 12} [get_ports {sfp_led[1]}]
set_false_path -to [get_ports {led_hb sfp_led[*]}]
set_false_path -from [get_ports {sfp_mod_abs[*] sfp_los[*] sfp_tx_fault[*]}]
