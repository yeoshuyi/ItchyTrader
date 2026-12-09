// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP examples/eth_sfp/rtl/as02mc04_eth_sfp.sv: 10GBASE-R only, with the
// low-latency MAC/PCS (eth_ll_test_port) in place of the BSP MAC/PCS.
//
// Bring-up design: a link test on both SFP cages of the AS02MC04. Per cage, a frame generator sends
// through the low-latency MAC/PCS and the GTY, and a checker counts what comes back (transceiver
// loopback, a cable to the other cage, or a partner NIC). SFP1 can send frames from a frame
// injector instead, and each cage measures the loop latency of what it receives, from the start
// block leaving a MAC to the start block arriving out of its receive clock crossing.
// The registers (csr/eth_ll.yaml) sit on the JTAG-to-AXI master. Up to 0x3C they keep the BSP
// Ethernet example's layout, with EXAMPLE = "E10L" (transceiver buffers used) or "E10B"
// (bypassed) and extra STATUS bits for clock-crossing overflow and buffer-bypass alignment errors.
// Parameters : SYNC_STAGES (receive clock crossing synchroniser depth, 1 or 2),
//              GT_BUFFER_BYPASS (0 = transceiver TX/RX buffers used, 1 = bypassed)
// Latency    : n/a (board top); the loop through the MAC/PCS and transceivers is measured on the
//              board by the latency probes (docs/mac.md)
// Back-press.: n/a (board top)
// Resources  : two MAC/PCS test ports, two latency meters, the injector and the transceivers

`default_nettype none

module top_eth_ll #(
    parameter int unsigned SYNC_STAGES      = 2,
    parameter bit          GT_BUFFER_BYPASS = 1'b0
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

    localparam logic [31:0] EXAMPLE = GT_BUFFER_BYPASS ? 32'h4531_3042 : 32'h4531_304C;

    logic [1:0]       gen_enable_reg, tx_polarity_reg, rx_polarity_reg, probe_cross;
    logic [2:0]       sfp0_loopback, sfp1_loopback;
    logic             gt_reset_reg, inject_sel, inject_run, inject_busy, probe_freeze, probe_clear;
    logic [13:0]      frame_len;
    logic [15:0]      inject_len, inject_count, inject_gap;
    logic [7:0]       inject_addr, probe_bin_sel;
    logic [1:0]       inject_data_wr, lat_unmatched, lat_busy;
    logic [1:0][31:0] inject_data, tx_frames, rx_ok, rx_bad, rx_seq_err, lat_count, lat_sum_lo;
    logic [1:0][31:0] lat_bin;
    logic [1:0][15:0] lat_min, lat_max, lat_sum_hi;
    logic             qpll0_lock_s, tx_done_s, tx_align_error_s;
    logic [1:0]       block_lock, overflow, rx_done_s, rx_align_error_s, power_good_s, mod_abs_s;
    logic [1:0]       los_s, tx_fault_s;

    eth_ll_csr #(.EXAMPLE(EXAMPLE)) regs_i (
        .clk(clk), .rst(rst),
        .s_axil_awaddr(axil_awaddr[7:0]), .s_axil_awvalid(axil_awvalid),
        .s_axil_awready(axil_awready), .s_axil_wdata(axil_wdata), .s_axil_wstrb(axil_wstrb),
        .s_axil_wvalid(axil_wvalid), .s_axil_wready(axil_wready), .s_axil_bresp(axil_bresp),
        .s_axil_bvalid(axil_bvalid), .s_axil_bready(axil_bready),
        .s_axil_araddr(axil_araddr[7:0]), .s_axil_arvalid(axil_arvalid),
        .s_axil_arready(axil_arready), .s_axil_rdata(axil_rdata), .s_axil_rresp(axil_rresp),
        .s_axil_rvalid(axil_rvalid), .s_axil_rready(axil_rready),
        .scratch(),
        .ctrl_gen_enable(gen_enable_reg), .ctrl_sfp0_loopback(sfp0_loopback),
        .ctrl_sfp1_loopback(sfp1_loopback), .ctrl_tx_polarity(tx_polarity_reg),
        .ctrl_rx_polarity(rx_polarity_reg), .ctrl_gt_reset(gt_reset_reg),
        .frame_len(frame_len),
        .status_qpll0_lock(qpll0_lock_s), .status_tx_done(tx_done_s),
        .status_rx_done(&rx_done_s), .status_block_lock(block_lock),
        .status_power_good(power_good_s), .status_mod_abs(mod_abs_s), .status_los(los_s),
        .status_tx_fault(tx_fault_s), .status_cdc_overflow(overflow),
        .status_tx_align_error(tx_align_error_s), .status_rx_align_error(rx_align_error_s),
        .tx_frames(tx_frames), .rx_ok(rx_ok), .rx_bad(rx_bad), .rx_seq_err(rx_seq_err),
        .inject_ctrl_sel(inject_sel), .inject_ctrl_run(inject_run),
        .inject_ctrl_busy(inject_busy), .inject_frame_len(inject_len),
        .inject_frame_count(inject_count), .inject_gap(inject_gap), .inject_addr(inject_addr),
        .inject_data(inject_data), .inject_data_wr(inject_data_wr),
        .probe_ctrl_cross(probe_cross), .probe_ctrl_freeze(probe_freeze),
        .probe_ctrl_clear(probe_clear), .probe_ctrl_bin_sel(probe_bin_sel),
        .lat_min(lat_min), .lat_max(lat_max), .lat_count(lat_count), .lat_sum_lo(lat_sum_lo),
        .lat_sum_hi(lat_sum_hi), .lat_bin(lat_bin), .lat_status_unmatched(lat_unmatched),
        .lat_status_busy(lat_busy)
    );

    // The register block decodes 256 bytes; the map repeats above that, as in the BSP example.
    // Writing inject_data[0] only holds the low half until inject_data[1] stores the word.
    wire unused_ok = &{1'b0, axil_awaddr[31:8], axil_araddr[31:8], inject_data_wr[0], 1'b0};

    // ------------------------------------------------------------------ transceivers
    wire sfp_refclk;
    IBUFDS_GTE4 ibufds_sfp_ref (.I(sfp_refclk_p), .IB(sfp_refclk_n), .CEB(1'b0), .O(sfp_refclk), .ODIV2());

    wire         tx_clk, qpll0_lock, tx_done;
    wire [1:0]   rx_clk, rx_done, gt_power_good;
    wire [2:0]   align_error;
    wire [127:0] gt_tx_data, gt_rx_data;
    logic [5:0]  gt_loopback;
    logic [1:0]  gt_tx_polarity, gt_rx_polarity;

    assign gt_loopback = {sfp0_loopback, sfp1_loopback};
    for (genvar p = 0; p < 2; p++) begin : g_gt_ctrl
        assign gt_tx_polarity[1 - p] = tx_polarity_reg[p];
        assign gt_rx_polarity[1 - p] = rx_polarity_reg[p];
    end

    gt_sfp_pair #(.BUFFER_BYPASS(GT_BUFFER_BYPASS)) gt_i (
        .freerun_clk(clk), .reset_all(rst || gt_reset_reg), .refclk(sfp_refclk),
        .rx_p({sfp_rx_p[0], sfp_rx_p[1]}), .rx_n({sfp_rx_n[0], sfp_rx_n[1]}),
        .tx_p({sfp_tx_p[0], sfp_tx_p[1]}), .tx_n({sfp_tx_n[0], sfp_tx_n[1]}),
        .loopback(gt_loopback), .tx_polarity(gt_tx_polarity), .rx_polarity(gt_rx_polarity),
        .tx_clk(tx_clk), .tx_data(gt_tx_data),
        .rx_clk(rx_clk), .rx_data(gt_rx_data),
        .qpll0_lock(qpll0_lock), .tx_done(tx_done), .rx_done(rx_done), .align_error(align_error),
        .power_good(gt_power_good)
    );

    // ------------------------------------------------------------------ Ethernet ports
    logic tx_rst;
    bsp_sync_bit #(.INIT(1'b1)) sync_tx_rst (.clk(tx_clk), .d(!tx_done), .q(tx_rst));

    // Frame injector on SFP1: settings cross into tx_clk as held values, run's rising edge starts it.
    logic [63:0] inj_tdata;
    logic [7:0]  inj_tkeep;
    logic        inj_tvalid, inj_tready, inj_tlast, inj_tuser;
    logic        inj_sel_tx, inj_run_tx, inj_run_q, inj_busy_tx;
    logic [15:0] inj_len_tx, inj_count_tx, inj_gap_tx;

    cdc_hold_bus #(.W(50)) sync_inject (
        .dst_clk(tx_clk),
        .d({inject_sel, inject_run, inject_len, inject_count, inject_gap}),
        .q({inj_sel_tx, inj_run_tx, inj_len_tx, inj_count_tx, inj_gap_tx})
    );

    always_ff @(posedge tx_clk) begin
        inj_run_q <= inj_run_tx;
    end

    pkt_inject #(.WORDS(256)) inject_i (
        .wr_clk(clk), .wr_en(inject_data_wr[1]), .wr_addr(inject_addr),
        .wr_data({inject_data[1], inject_data[0]}),
        .clk(tx_clk), .rst(tx_rst), .start(inj_run_tx && !inj_run_q), .len(inj_len_tx),
        .count(inj_count_tx), .gap(inj_gap_tx), .busy(inj_busy_tx),
        .m_axis_tdata(inj_tdata), .m_axis_tkeep(inj_tkeep), .m_axis_tvalid(inj_tvalid),
        .m_axis_tlast(inj_tlast), .m_axis_tuser(inj_tuser), .m_axis_tready(inj_tready)
    );
    bsp_sync_bit sync_inj_busy (.clk(clk), .d(inj_busy_tx), .q(inject_busy));

    // Loop latency probes: port p times its received frames from the start of frames sent by
    // itself (transceiver loopback) or by the other cage (a cable between them).
    logic [1:0] tx_started, rx_sof, probe_cross_tx, inj_ready;
    cdc_hold_bus #(.W(2)) sync_cross (.dst_clk(tx_clk), .d(probe_cross), .q(probe_cross_tx));

    for (genvar p = 0; p < 2; p++) begin : g_port
        localparam int G = 1 - p;

        logic        rx_rst, gen_enable, lock_tx, overflow_tx;
        logic [13:0] gen_len;
        logic [31:0] tx_count, ok_count, bad_count, seq_count;
        bsp_sync_bit #(.INIT(1'b1)) sync_rx_rst (.clk(rx_clk[G]), .d(!rx_done[G]), .q(rx_rst));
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
            .inj_sel(p == 1 && inj_sel_tx), .inj_tdata(inj_tdata), .inj_tkeep(inj_tkeep),
            .inj_tvalid(p == 1 && inj_tvalid), .inj_tlast(inj_tlast), .inj_tuser(inj_tuser),
            .inj_tready(inj_ready[p]), .tx_started(tx_started[p]), .rx_sof(rx_sof[p]),
            .block_lock(lock_tx), .cdc_overflow(overflow_tx),
            .tx_frames(tx_count), .rx_ok(ok_count), .rx_bad(bad_count), .rx_seq_err(seq_count)
        );

        bsp_cdc_gray_count cdc_tx  (.src_clk(tx_clk), .src_count(tx_count),  .dst_clk(clk), .dst_count(tx_frames[p]));
        bsp_cdc_gray_count cdc_ok  (.src_clk(tx_clk), .src_count(ok_count),  .dst_clk(clk), .dst_count(rx_ok[p]));
        bsp_cdc_gray_count cdc_bad (.src_clk(tx_clk), .src_count(bad_count), .dst_clk(clk), .dst_count(rx_bad[p]));
        bsp_cdc_gray_count cdc_seq (.src_clk(tx_clk), .src_count(seq_count), .dst_clk(clk), .dst_count(rx_seq_err[p]));
        bsp_sync_bit sync_lock (.clk(clk), .d(lock_tx), .q(block_lock[p]));
        bsp_sync_bit sync_ovf  (.clk(clk), .d(overflow_tx), .q(overflow[p]));

        lat_meter #(.BINS(256)) meter_i (
            .clk(tx_clk), .rst(tx_rst),
            .start(probe_cross_tx[p] ? tx_started[1 - p] : tx_started[p]), .stop(rx_sof[p]),
            .host_clk(clk), .host_freeze(probe_freeze), .host_clear(probe_clear),
            .host_bin_sel(probe_bin_sel), .host_min(lat_min[p]), .host_max(lat_max[p]),
            .host_count(lat_count[p]), .host_sum({lat_sum_hi[p], lat_sum_lo[p]}),
            .host_bin_count(lat_bin[p]), .host_unmatched(lat_unmatched[p]),
            .host_busy(lat_busy[p])
        );
    end
    assign inj_tready = inj_ready[1];  // port 0 never selects the injector
    wire unused_ready = &{1'b0, inj_ready[0], 1'b0};

    // ------------------------------------------------------------------ status and LEDs
    bsp_sync_bit sync_qpll  (.clk(clk), .d(qpll0_lock),     .q(qpll0_lock_s));
    bsp_sync_bit sync_txd   (.clk(clk), .d(tx_done),        .q(tx_done_s));
    bsp_sync_bit sync_txerr (.clk(clk), .d(align_error[0]), .q(tx_align_error_s));
    for (genvar p = 0; p < 2; p++) begin : g_status
        bsp_sync_bit sync_rxd   (.clk(clk), .d(rx_done[1 - p]),       .q(rx_done_s[p]));
        bsp_sync_bit sync_rxerr (.clk(clk), .d(align_error[2 - p]),   .q(rx_align_error_s[p]));
        bsp_sync_bit sync_pg    (.clk(clk), .d(gt_power_good[1 - p]), .q(power_good_s[p]));
        bsp_sync_bit sync_abs   (.clk(clk), .d(sfp_mod_abs[p]),       .q(mod_abs_s[p]));
        bsp_sync_bit sync_los   (.clk(clk), .d(sfp_los[p]),           .q(los_s[p]));
        bsp_sync_bit sync_fault (.clk(clk), .d(sfp_tx_fault[p]),      .q(tx_fault_s[p]));
    end

    logic [26:0] div = '0;
    always_ff @(posedge clk) begin
        div <= div + 1'b1;
    end
    assign led_hb  = div[26];
    assign sfp_led = block_lock;

endmodule

`default_nettype wire
