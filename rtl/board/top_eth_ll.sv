// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP examples/eth_sfp/rtl/as02mc04_eth_sfp.sv: 10GBASE-R only, with the
// low-latency MAC/PCS (eth_ll_test_port) in place of the BSP MAC/PCS.
//
// Bring-up design: a link test on both SFP cages of the AS02MC04. Per cage, a frame generator sends
// through the low-latency MAC/PCS and the GTY, and a checker counts what comes back (transceiver
// loopback, a cable to the other cage, or a partner NIC). Control and counters use the BSP's
// eth_sfp_regs map over the JTAG-to-AXI master, with EXAMPLE = "E10L" and two extra STATUS bits:
//   STATUS[19:18] receive clock-crossing overflow per port (sticky; must stay 0)
// Parameters : SYNC_STAGES (receive clock crossing synchroniser depth, 1 or 2)

`default_nettype none

module top_eth_ll #(
    parameter int unsigned SYNC_STAGES = 2
) (
    input  wire        clk_100m_p,
    input  wire        clk_100m_n,
    input  wire        sfp_refclk_p,
    input  wire        sfp_refclk_n,

    input  wire  [1:0] sfp_rx_p,
    input  wire  [1:0] sfp_rx_n,
    output logic [1:0] sfp_tx_p,
    output logic [1:0] sfp_tx_n,

    input  wire  [1:0] sfp_mod_abs,
    input  wire  [1:0] sfp_los,
    input  wire  [1:0] sfp_tx_fault,

    output logic [1:0] sfp_led,
    output logic       led_hb
);

    // The transceiver wizard orders channels by location: index 0 = X0Y14 (SFP1), 1 = X0Y15 (SFP0),
    // so SFP port p uses transceiver index 1 - p.

    // ------------------------------------------------------------------ system clock and reset
    wire clk_100m_ibuf, clk;
    IBUFDS ibufds_sys (.I(clk_100m_p), .IB(clk_100m_n), .O(clk_100m_ibuf));
    BUFG   bufg_sys   (.I(clk_100m_ibuf), .O(clk));

    logic [15:0] por_sr = '1;
    always_ff @(posedge clk) begin
        por_sr <= {por_sr[14:0], 1'b0};
    end
    wire rst = por_sr[15];

    // ------------------------------------------------------------------ register block
    wire [31:0] axil_awaddr, axil_wdata, axil_araddr, axil_rdata;
    wire [3:0]  axil_wstrb;
    wire [1:0]  axil_bresp, axil_rresp;
    wire        axil_awvalid, axil_awready, axil_wvalid, axil_wready, axil_bvalid, axil_bready;
    wire        axil_arvalid, axil_arready, axil_rvalid, axil_rready;

    jtag_axi_0 jtag_axi_i (
        .aclk(clk), .aresetn(!rst),
        .m_axi_awaddr(axil_awaddr), .m_axi_awprot(), .m_axi_awvalid(axil_awvalid),
        .m_axi_awready(axil_awready), .m_axi_wdata(axil_wdata), .m_axi_wstrb(axil_wstrb),
        .m_axi_wvalid(axil_wvalid), .m_axi_wready(axil_wready), .m_axi_bresp(axil_bresp),
        .m_axi_bvalid(axil_bvalid), .m_axi_bready(axil_bready), .m_axi_araddr(axil_araddr),
        .m_axi_arprot(), .m_axi_arvalid(axil_arvalid), .m_axi_arready(axil_arready),
        .m_axi_rdata(axil_rdata), .m_axi_rresp(axil_rresp), .m_axi_rvalid(axil_rvalid),
        .m_axi_rready(axil_rready)
    );

    logic [31:0] status;
    logic [1:0]  gen_enable_reg, tx_polarity_reg, rx_polarity_reg;
    logic [2:0]  loopback_reg [2];
    logic        gt_reset_reg;
    logic [13:0] frame_len;
    logic [31:0] tx_frames [2];
    logic [31:0] rx_ok [2];
    logic [31:0] rx_bad [2];
    logic [31:0] rx_seq_err [2];

    eth_sfp_regs #(.EXAMPLE(32'h4531_304C)) regs_i (
        .clk(clk), .rst(rst),
        .s_axil_awaddr(axil_awaddr), .s_axil_awvalid(axil_awvalid), .s_axil_awready(axil_awready),
        .s_axil_wdata(axil_wdata), .s_axil_wstrb(axil_wstrb), .s_axil_wvalid(axil_wvalid),
        .s_axil_wready(axil_wready), .s_axil_bresp(axil_bresp), .s_axil_bvalid(axil_bvalid),
        .s_axil_bready(axil_bready), .s_axil_araddr(axil_araddr), .s_axil_arvalid(axil_arvalid),
        .s_axil_arready(axil_arready), .s_axil_rdata(axil_rdata), .s_axil_rresp(axil_rresp),
        .s_axil_rvalid(axil_rvalid), .s_axil_rready(axil_rready),
        .gen_enable(gen_enable_reg), .gt_loopback(loopback_reg), .gt_tx_polarity(tx_polarity_reg),
        .gt_rx_polarity(rx_polarity_reg), .gt_reset(gt_reset_reg), .frame_len(frame_len),
        .status(status), .tx_frames(tx_frames), .rx_ok(rx_ok), .rx_bad(rx_bad),
        .rx_seq_err(rx_seq_err)
    );

    // ------------------------------------------------------------------ transceivers
    wire sfp_refclk;
    IBUFDS_GTE4 ibufds_sfp_ref (.I(sfp_refclk_p), .IB(sfp_refclk_n), .CEB(1'b0), .O(sfp_refclk), .ODIV2());

    wire         tx_clk, tx_clk_active, qpll0_lock, tx_done, rx_done;
    wire [1:0]   rx_outclk, rx_pma_reset_done, tx_pma_reset_done, gt_power_good;
    wire [1:0]   rx_clk;
    logic [1:0]  rx_clk_active;
    wire [127:0] gt_tx_data, gt_rx_data;
    logic [5:0]  gt_loopback;
    logic [1:0]  gt_tx_polarity, gt_rx_polarity;

    for (genvar p = 0; p < 2; p++) begin : g_gt_ctrl
        assign gt_loopback[3*(1 - p) +: 3] = loopback_reg[p];
        assign gt_tx_polarity[1 - p]       = tx_polarity_reg[p];
        assign gt_rx_polarity[1 - p]       = rx_polarity_reg[p];
    end

    gt_sfp gt_i (
        .gtwiz_userclk_tx_reset_in(!(&tx_pma_reset_done)),
        .gtwiz_userclk_tx_srcclk_out(), .gtwiz_userclk_tx_usrclk_out(),
        .gtwiz_userclk_tx_usrclk2_out(tx_clk), .gtwiz_userclk_tx_active_out(tx_clk_active),
        .gtwiz_userclk_rx_active_in(&rx_clk_active),
        .gtwiz_reset_clk_freerun_in(clk), .gtwiz_reset_all_in(rst || gt_reset_reg),
        .gtwiz_reset_tx_pll_and_datapath_in(1'b0), .gtwiz_reset_tx_datapath_in(1'b0),
        .gtwiz_reset_rx_pll_and_datapath_in(1'b0), .gtwiz_reset_rx_datapath_in(1'b0),
        .gtwiz_reset_rx_cdr_stable_out(), .gtwiz_reset_tx_done_out(tx_done),
        .gtwiz_reset_rx_done_out(rx_done),
        .gtwiz_userdata_tx_in(gt_tx_data), .gtwiz_userdata_rx_out(gt_rx_data),
        .gtrefclk00_in(sfp_refclk), .qpll0lock_out(qpll0_lock), .qpll0outclk_out(),
        .qpll0outrefclk_out(),
        .gtyrxn_in({sfp_rx_n[0], sfp_rx_n[1]}), .gtyrxp_in({sfp_rx_p[0], sfp_rx_p[1]}),
        .loopback_in(gt_loopback), .rxpolarity_in(gt_rx_polarity), .txpolarity_in(gt_tx_polarity),
        .rxusrclk_in(rx_clk), .rxusrclk2_in(rx_clk),
        .gtpowergood_out(gt_power_good),
        .gtytxn_out({sfp_tx_n[0], sfp_tx_n[1]}), .gtytxp_out({sfp_tx_p[0], sfp_tx_p[1]}),
        .rxoutclk_out(rx_outclk), .rxpmaresetdone_out(rx_pma_reset_done), .rxprgdivresetdone_out(),
        .txpmaresetdone_out(tx_pma_reset_done), .txprgdivresetdone_out()
    );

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

    // ------------------------------------------------------------------ Ethernet ports
    logic tx_rst;
    bsp_sync_bit #(.INIT(1'b1)) sync_tx_rst (.clk(tx_clk), .d(!(tx_done && tx_clk_active)), .q(tx_rst));

    logic [1:0] block_lock, overflow;

    for (genvar p = 0; p < 2; p++) begin : g_port
        localparam int G = 1 - p;

        logic        rx_rst, gen_enable, lock_tx, overflow_tx;
        logic [13:0] gen_len;
        logic [31:0] tx_count, ok_count, bad_count, seq_count;
        bsp_sync_bit #(.INIT(1'b1)) sync_rx_rst (.clk(rx_clk[G]), .d(!rx_done), .q(rx_rst));
        bsp_sync_bit sync_gen_en (.clk(tx_clk), .d(gen_enable_reg[p]), .q(gen_enable));
        for (genvar i = 0; i < 14; i++) begin : g_len
            bsp_sync_bit sync_len (.clk(tx_clk), .d(frame_len[i]), .q(gen_len[i]));
        end

        eth_ll_test_port #(
            .SRC_MAC(48'h02_00_00_00_00_00 | 48'(p)), .SYNC_STAGES(SYNC_STAGES)
        ) port_i (
            .clk(tx_clk), .rst(tx_rst), .rx_clk(rx_clk[G]), .rx_rst(rx_rst),
            .serdes_rx_data(gt_rx_data[64*G +: 64]), .serdes_tx_data(gt_tx_data[64*G +: 64]),
            .gen_enable(gen_enable), .gen_len(gen_len),
            .block_lock(lock_tx), .cdc_overflow(overflow_tx),
            .tx_frames(tx_count), .rx_ok(ok_count), .rx_bad(bad_count), .rx_seq_err(seq_count)
        );

        bsp_cdc_gray_count cdc_tx  (.src_clk(tx_clk), .src_count(tx_count),  .dst_clk(clk), .dst_count(tx_frames[p]));
        bsp_cdc_gray_count cdc_ok  (.src_clk(tx_clk), .src_count(ok_count),  .dst_clk(clk), .dst_count(rx_ok[p]));
        bsp_cdc_gray_count cdc_bad (.src_clk(tx_clk), .src_count(bad_count), .dst_clk(clk), .dst_count(rx_bad[p]));
        bsp_cdc_gray_count cdc_seq (.src_clk(tx_clk), .src_count(seq_count), .dst_clk(clk), .dst_count(rx_seq_err[p]));
        bsp_sync_bit sync_lock (.clk(clk), .d(lock_tx), .q(block_lock[p]));
        bsp_sync_bit sync_ovf  (.clk(clk), .d(overflow_tx), .q(overflow[p]));
    end

    // ------------------------------------------------------------------ status and LEDs
    logic qpll0_lock_s, tx_done_s, rx_done_s;
    logic [1:0] power_good_s, mod_abs_s, los_s, tx_fault_s;
    bsp_sync_bit sync_qpll (.clk(clk), .d(qpll0_lock), .q(qpll0_lock_s));
    bsp_sync_bit sync_txd  (.clk(clk), .d(tx_done),    .q(tx_done_s));
    bsp_sync_bit sync_rxd  (.clk(clk), .d(rx_done),    .q(rx_done_s));
    for (genvar p = 0; p < 2; p++) begin : g_status
        bsp_sync_bit sync_pg    (.clk(clk), .d(gt_power_good[1 - p]), .q(power_good_s[p]));
        bsp_sync_bit sync_abs   (.clk(clk), .d(sfp_mod_abs[p]),  .q(mod_abs_s[p]));
        bsp_sync_bit sync_los   (.clk(clk), .d(sfp_los[p]),      .q(los_s[p]));
        bsp_sync_bit sync_fault (.clk(clk), .d(sfp_tx_fault[p]), .q(tx_fault_s[p]));
    end

    assign status = {12'd0, overflow, tx_fault_s, los_s, mod_abs_s, 2'd0, power_good_s, 2'd0,
                     block_lock, 1'b0, rx_done_s, tx_done_s, qpll0_lock_s};

    logic [26:0] div = '0;
    always_ff @(posedge clk) begin
        div <= div + 1'b1;
    end
    assign led_hb  = div[26];
    assign sfp_led = block_lock;

endmodule

`default_nettype wire
