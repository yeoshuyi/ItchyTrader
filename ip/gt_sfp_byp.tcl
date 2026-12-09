# Transceivers for both SFP cages with the TX and RX buffers bypassed (see gt_sfp_config.tcl).
source [file join [file dirname [info script]] gt_sfp_config.tcl]
gt_sfp_create gt_sfp_byp 1
