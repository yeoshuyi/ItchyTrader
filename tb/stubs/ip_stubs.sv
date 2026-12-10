// Port stubs of this repo's own IP cores, for Verilator lint and simulation of the board tops
// (the BSP's stubs in bsp/lib/lint/xilinx_stubs.sv cover the primitives and the BSP's IP).
// The port lists are copied from each core's instantiation template; outputs are left undriven.

`default_nettype none

// ip/gt_sfp_byp.tcl: gt_sfp with the TX and RX buffers bypassed (RX alignment per channel).
module gt_sfp_byp (
    input  wire [0:0]   gtwiz_userclk_tx_reset_in,
    output wire [0:0]   gtwiz_userclk_tx_srcclk_out, output wire [0:0] gtwiz_userclk_tx_usrclk_out,
    output wire [0:0]   gtwiz_userclk_tx_usrclk2_out, output wire [0:0] gtwiz_userclk_tx_active_out,
    input  wire [1:0]   gtwiz_userclk_rx_active_in,
    input  wire [0:0]   gtwiz_buffbypass_tx_reset_in, input wire [0:0] gtwiz_buffbypass_tx_start_user_in,
    output wire [0:0]   gtwiz_buffbypass_tx_done_out, output wire [0:0] gtwiz_buffbypass_tx_error_out,
    input  wire [1:0]   gtwiz_buffbypass_rx_reset_in, input wire [1:0] gtwiz_buffbypass_rx_start_user_in,
    output wire [1:0]   gtwiz_buffbypass_rx_done_out, output wire [1:0] gtwiz_buffbypass_rx_error_out,
    input  wire [0:0]   gtwiz_reset_clk_freerun_in, input wire [0:0] gtwiz_reset_all_in,
    input  wire [0:0]   gtwiz_reset_tx_pll_and_datapath_in, input wire [0:0] gtwiz_reset_tx_datapath_in,
    input  wire [0:0]   gtwiz_reset_rx_pll_and_datapath_in, input wire [0:0] gtwiz_reset_rx_datapath_in,
    output wire [0:0]   gtwiz_reset_rx_cdr_stable_out, output wire [0:0] gtwiz_reset_tx_done_out,
    output wire [0:0]   gtwiz_reset_rx_done_out,
    input  wire [127:0] gtwiz_userdata_tx_in, output wire [127:0] gtwiz_userdata_rx_out,
    input  wire [0:0]   gtrefclk00_in, output wire [0:0] qpll0lock_out,
    output wire [0:0]   qpll0outclk_out, output wire [0:0] qpll0outrefclk_out,
    input  wire [1:0]   gtyrxn_in, input wire [1:0] gtyrxp_in,
    input  wire [5:0]   loopback_in, input wire [1:0] rxpolarity_in, input wire [1:0] txpolarity_in,
    input  wire [1:0]   rxusrclk_in, input wire [1:0] rxusrclk2_in,
    output wire [1:0]   gtpowergood_out, output wire [1:0] gtytxn_out, output wire [1:0] gtytxp_out,
    output wire [1:0]   rxoutclk_out, output wire [1:0] rxpmaresetdone_out,
    output wire [1:0]   txpmaresetdone_out, output wire [1:0] txprgdivresetdone_out
);
endmodule

`default_nettype wire
