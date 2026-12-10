// Low-latency 10GBASE-R receive path: raw transceiver words to frames in the shared clock.
//
//   rx_clk: eth_rx_gearbox -> eth_block_lock, eth_rx_descramble (combinational) -> eth_rx_cdc write
//   clk   : eth_rx_cdc read -> eth_rx_deframe (early view, aligned stream) -> eth_rx_fcs
// The descrambler has no register of its own: it feeds the crossing FIFO, whose LUTRAM write is the
// next register. Blocks cross only while block lock holds, and a frame open when lock is lost is
// cut. The decoder to XGMII is gone: framing reads the block types directly.
// See eth_rx_deframe for the early view and the aligned stream (FCS included), and eth_rx_fcs for
// the verdict side band.
// Parameters : CDC_DEPTH, SYNC_STAGES (see eth_rx_cdc)
// Latency    : transceiver word completing a block -> that block in the early view:
//              1 (gearbox) + SYNC_STAGES + 1 (crossing, by read edges) cycles; m_axis 1 more
// Back-press.: none
// Resources  : see the submodules

`default_nettype none

module eth_rx_ll #(
    parameter int unsigned CDC_DEPTH   = 16,
    parameter int unsigned SYNC_STAGES = 2
) (
    input  wire         rx_clk,
    input  wire         rx_rst,
    input  wire  [63:0] serdes_rx_data,

    input  wire         clk,
    input  wire         rst,
    output logic        block_lock,     // synchronised to clk
    output logic        cdc_overflow,   // sticky, synchronised to clk

    output logic        sof,
    output logic        bad_block,
    output logic        early_valid,
    output logic [63:0] early_bytes,
    output logic [63:0] early_prev,
    output logic [11:0] early_blk,
    output logic        early_shift,
    output logic        early_last,
    output logic [2:0]  early_n,

    output logic [63:0] m_axis_tdata,
    output logic [7:0]  m_axis_tkeep,
    output logic        m_axis_tvalid,
    output logic        m_axis_tlast,
    output logic        m_axis_tuser,
    output logic        fcs_valid,
    output logic        fcs_bad
);

    // ------------------------------------------------------------------ rx_clk
    logic [1:0]  gb_header, dsc_header;
    logic [63:0] gb_payload, dsc_payload;
    logic        gb_valid, slip, locked, overflow_rx;

    eth_rx_gearbox gearbox_i (
        .clk(rx_clk), .rst(rx_rst), .in_data(serdes_rx_data), .slip(slip),
        .out_header(gb_header), .out_payload(gb_payload), .out_valid(gb_valid)
    );

    eth_block_lock block_lock_i (
        .clk(rx_clk), .rst(rx_rst), .header(gb_header), .valid(gb_valid),
        .slip(slip), .locked(locked)
    );

    eth_rx_descramble #(.OUT_REG(1'b0)) descramble_i (
        .clk(rx_clk), .en(gb_valid), .in_header(gb_header), .in_payload(gb_payload),
        .out_header(dsc_header), .out_payload(dsc_payload)
    );

    // ------------------------------------------------------------------ crossing
    logic        blk_valid;
    logic [1:0]  blk_header;
    logic [63:0] blk_payload;

    eth_rx_cdc #(.DEPTH(CDC_DEPTH), .SYNC_STAGES(SYNC_STAGES)) cdc_i (
        .wr_clk(rx_clk), .wr_rst(rx_rst), .wr_valid(gb_valid && locked),
        .wr_header(dsc_header), .wr_payload(dsc_payload), .overflow(overflow_rx),
        .rd_clk(clk), .rd_rst(rst), .rd_valid(blk_valid),
        .rd_header(blk_header), .rd_payload(blk_payload)
    );

    bsp_sync_bit #(.STAGES(2)) lock_sync_i (.clk(clk), .d(locked), .q(block_lock));
    bsp_sync_bit #(.STAGES(2)) overflow_sync_i (.clk(clk), .d(overflow_rx), .q(cdc_overflow));

    // ------------------------------------------------------------------ clk
    eth_rx_deframe deframe_i (
        .clk(clk), .rst(rst), .lock(block_lock),
        .in_valid(blk_valid), .in_header(blk_header), .in_payload(blk_payload),
        .sof(sof), .bad_block(bad_block),
        .early_valid(early_valid), .early_bytes(early_bytes), .early_prev(early_prev),
        .early_blk(early_blk), .early_shift(early_shift), .early_last(early_last), .early_n(early_n),
        .m_axis_tdata(m_axis_tdata), .m_axis_tkeep(m_axis_tkeep), .m_axis_tvalid(m_axis_tvalid),
        .m_axis_tlast(m_axis_tlast), .m_axis_tuser(m_axis_tuser)
    );

    eth_rx_fcs fcs_i (
        .clk(clk), .rst(rst),
        .s_axis_tdata(m_axis_tdata), .s_axis_tkeep(m_axis_tkeep), .s_axis_tvalid(m_axis_tvalid),
        .s_axis_tlast(m_axis_tlast), .s_axis_tuser(m_axis_tuser),
        .fcs_valid(fcs_valid), .fcs_bad(fcs_bad)
    );

endmodule

`default_nettype wire
