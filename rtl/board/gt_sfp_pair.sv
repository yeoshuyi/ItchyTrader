// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP examples/eth_sfp/rtl/as02mc04_eth_sfp.sv (transceiver and RX user
// clocks), with an option to bypass the transceiver buffers.
//
// Both SFP cages' GTY transceivers as a raw 10.3125 Gb/s PMA, plus each channel's RX user clock.
// BUFFER_BYPASS = 0 uses the TX buffer and the RX elastic buffer (IP gt_sfp). BUFFER_BYPASS = 1
// bypasses both (IP gt_sfp_byp) to remove their latency: the TX side of both channels is
// phase-aligned to the shared transmit clock, and each RX side to its own recovered clock, by the
// wizard's alignment controllers after every reset. tx_done / rx_done then also wait for that
// alignment, and align_error reports a failed one.
// tx_done and rx_done are in freerun_clk: the reset controller's done (which already waits for the
// user clocks) and the buffer-bypass alignment done are each synchronised, then combined, so no
// logic sits in front of a synchroniser. align_error comes straight from the alignment controllers.
// The polarity controls are static settings; each is synchronised into the clock of its pin.
// Channels are in the wizard's order: index 0 = X0Y14 (SFP1), 1 = X0Y15 (SFP0).
// Parameters : BUFFER_BYPASS (0 or 1)
// Latency    : the transceiver's own, measured on hardware; tx_done / rx_done 3 freerun_clk cycles
//              after their last condition
// Back-press.: none
// Resources  : two GTY channels, one QPLL, two BUFG_GT, about 30 flip-flops

`default_nettype none

module gt_sfp_pair #(
    parameter bit BUFFER_BYPASS = 1'b0
) (
    input  wire          freerun_clk,
    input  wire          reset_all,
    input  wire          refclk,
    input  wire  [1:0]   rx_p,
    input  wire  [1:0]   rx_n,
    output wire  [1:0]   tx_p,
    output wire  [1:0]   tx_n,
    input  wire  [5:0]   loopback,
    input  wire  [1:0]   tx_polarity,
    input  wire  [1:0]   rx_polarity,

    output wire          tx_clk,
    input  wire  [127:0] tx_data,
    output wire  [1:0]   rx_clk,
    output wire  [127:0] rx_data,

    output wire          qpll0_lock,
    output logic         tx_done,
    output logic [1:0]   rx_done,
    output wire  [2:0]   align_error,    // {RX channel 1, RX channel 0, TX}; 0 with the buffers
    output wire  [1:0]   power_good
);

    wire [1:0] rx_outclk, rx_pma_reset_done, tx_pma_reset_done;
    wire [1:0] rx_clk_active;
    wire       reset_tx_done, reset_rx_done;
    wire       tx_align_done;
    wire [1:0] rx_align_done;

    logic       tx_reset_done_s, tx_align_done_s, rx_reset_done_s;
    logic [1:0] rx_align_done_s, tx_polarity_s, rx_polarity_s;
    bsp_sync_bit sync_tx_reset (.clk(freerun_clk), .d(reset_tx_done), .q(tx_reset_done_s));
    bsp_sync_bit sync_tx_align (.clk(freerun_clk), .d(tx_align_done), .q(tx_align_done_s));
    bsp_sync_bit sync_rx_reset (.clk(freerun_clk), .d(reset_rx_done), .q(rx_reset_done_s));
    for (genvar g = 0; g < 2; g++) begin : g_sync
        bsp_sync_bit sync_rx_align (.clk(freerun_clk), .d(rx_align_done[g]), .q(rx_align_done_s[g]));
        bsp_sync_bit sync_tx_pol   (.clk(tx_clk),      .d(tx_polarity[g]),   .q(tx_polarity_s[g]));
        bsp_sync_bit sync_rx_pol   (.clk(rx_clk[g]),   .d(rx_polarity[g]),   .q(rx_polarity_s[g]));
    end

    if (BUFFER_BYPASS) begin : g_byp
        wire       tx_clk_active, tx_align_error;
        wire [1:0] rx_align_error;
        gt_sfp_byp ip_i (
            .gtwiz_userclk_tx_reset_in(!(&tx_pma_reset_done)),
            .gtwiz_userclk_tx_srcclk_out(), .gtwiz_userclk_tx_usrclk_out(),
            .gtwiz_userclk_tx_usrclk2_out(tx_clk), .gtwiz_userclk_tx_active_out(tx_clk_active),
            .gtwiz_userclk_rx_active_in(rx_clk_active),
            .gtwiz_buffbypass_tx_reset_in(!tx_clk_active), .gtwiz_buffbypass_tx_start_user_in(1'b0),
            .gtwiz_buffbypass_tx_done_out(tx_align_done),
            .gtwiz_buffbypass_tx_error_out(tx_align_error),
            .gtwiz_buffbypass_rx_reset_in(~rx_clk_active),
            .gtwiz_buffbypass_rx_start_user_in(2'b00),
            .gtwiz_buffbypass_rx_done_out(rx_align_done),
            .gtwiz_buffbypass_rx_error_out(rx_align_error),
            .gtwiz_reset_clk_freerun_in(freerun_clk), .gtwiz_reset_all_in(reset_all),
            .gtwiz_reset_tx_pll_and_datapath_in(1'b0), .gtwiz_reset_tx_datapath_in(1'b0),
            .gtwiz_reset_rx_pll_and_datapath_in(1'b0), .gtwiz_reset_rx_datapath_in(1'b0),
            .gtwiz_reset_rx_cdr_stable_out(), .gtwiz_reset_tx_done_out(reset_tx_done),
            .gtwiz_reset_rx_done_out(reset_rx_done),
            .gtwiz_userdata_tx_in(tx_data), .gtwiz_userdata_rx_out(rx_data),
            .gtrefclk00_in(refclk), .qpll0lock_out(qpll0_lock), .qpll0outclk_out(),
            .qpll0outrefclk_out(),
            .gtyrxn_in(rx_n), .gtyrxp_in(rx_p),
            .loopback_in(loopback), .rxpolarity_in(rx_polarity_s), .txpolarity_in(tx_polarity_s),
            .rxusrclk_in(rx_clk), .rxusrclk2_in(rx_clk),
            .gtpowergood_out(power_good), .gtytxn_out(tx_n), .gtytxp_out(tx_p),
            .rxoutclk_out(rx_outclk), .rxpmaresetdone_out(rx_pma_reset_done),
            .txpmaresetdone_out(tx_pma_reset_done), .txprgdivresetdone_out()
        );
        assign align_error = {rx_align_error, tx_align_error};
    end else begin : g_buf
        // The reset controller takes one RX user-clock-active flag for both channels.
        logic [1:0] rx_active_s;
        logic       rx_active_both;
        for (genvar g = 0; g < 2; g++) begin : g_rx_active
            bsp_sync_bit sync_active (.clk(freerun_clk), .d(rx_clk_active[g]), .q(rx_active_s[g]));
        end
        always_ff @(posedge freerun_clk) begin
            rx_active_both <= &rx_active_s;
        end
        gt_sfp ip_i (
            .gtwiz_userclk_tx_reset_in(!(&tx_pma_reset_done)),
            .gtwiz_userclk_tx_srcclk_out(), .gtwiz_userclk_tx_usrclk_out(),
            .gtwiz_userclk_tx_usrclk2_out(tx_clk), .gtwiz_userclk_tx_active_out(),
            .gtwiz_userclk_rx_active_in(rx_active_both),
            .gtwiz_reset_clk_freerun_in(freerun_clk), .gtwiz_reset_all_in(reset_all),
            .gtwiz_reset_tx_pll_and_datapath_in(1'b0), .gtwiz_reset_tx_datapath_in(1'b0),
            .gtwiz_reset_rx_pll_and_datapath_in(1'b0), .gtwiz_reset_rx_datapath_in(1'b0),
            .gtwiz_reset_rx_cdr_stable_out(), .gtwiz_reset_tx_done_out(reset_tx_done),
            .gtwiz_reset_rx_done_out(reset_rx_done),
            .gtwiz_userdata_tx_in(tx_data), .gtwiz_userdata_rx_out(rx_data),
            .gtrefclk00_in(refclk), .qpll0lock_out(qpll0_lock), .qpll0outclk_out(),
            .qpll0outrefclk_out(),
            .gtyrxn_in(rx_n), .gtyrxp_in(rx_p),
            .loopback_in(loopback), .rxpolarity_in(rx_polarity_s), .txpolarity_in(tx_polarity_s),
            .rxusrclk_in(rx_clk), .rxusrclk2_in(rx_clk),
            .gtpowergood_out(power_good), .gtytxn_out(tx_n), .gtytxp_out(tx_p),
            .rxoutclk_out(rx_outclk), .rxpmaresetdone_out(rx_pma_reset_done),
            .rxprgdivresetdone_out(), .txpmaresetdone_out(tx_pma_reset_done),
            .txprgdivresetdone_out()
        );
        assign tx_align_done = 1'b1;
        assign rx_align_done = 2'b11;
        assign align_error   = '0;
    end

    always_ff @(posedge freerun_clk) begin
        tx_done <= tx_reset_done_s && tx_align_done_s;
        rx_done <= {2{rx_reset_done_s}} & rx_align_done_s;
    end

    // Per-channel RX user clocks from the recovered clock, held in reset until the RX PMA is ready.
    for (genvar g = 0; g < 2; g++) begin : g_rx_userclk
        BUFG_GT bufg_gt_rx (
            .I(rx_outclk[g]), .CE(1'b1), .CEMASK(1'b0), .CLR(!rx_pma_reset_done[g]), .CLRMASK(1'b0),
            .DIV(3'd0), .O(rx_clk[g])
        );
        // Asynchronous clear: the recovered clock is stopped (BUFG_GT held in CLR) exactly while
        // rx_pma_reset_done is low, so a synchronous reset would never act.
        logic [1:0] active_sr;
        always_ff @(posedge rx_clk[g] or negedge rx_pma_reset_done[g]) begin
            if (!rx_pma_reset_done[g]) begin
                active_sr <= '0;
            end else begin
                active_sr <= {active_sr[0], 1'b1};
            end
        end
        assign rx_clk_active[g] = active_sr[1];
    end

endmodule

`default_nettype wire
