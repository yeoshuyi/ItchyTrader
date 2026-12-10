// One SFP cage's low-latency 10GBASE-R MAC/PCS: eth_rx_ll and eth_tx_ll side by side.
//
// Receive runs from the cage's recovered clock into the shared clk; transmit runs in clk. The
// ports are those of the two halves; see eth_rx_ll and eth_tx_ll.
// Parameters : CDC_DEPTH, SYNC_STAGES (receive clock crossing)
// Latency    : see eth_rx_ll and eth_tx_ll
// Back-press.: transmit tready only
// Resources  : see the submodules

`default_nettype none

module eth_mac_pcs_ll #(
    parameter int unsigned CDC_DEPTH   = 16,
    parameter int unsigned SYNC_STAGES = 2
) (
    input  wire         clk,
    input  wire         rst,

    input  wire         rx_clk,
    input  wire         rx_rst,
    input  wire  [63:0] serdes_rx_data,
    output logic [63:0] serdes_tx_data,

    output logic        block_lock,
    output logic        cdc_overflow,
    output logic        sof,
    output logic        bad_block,
    output logic        early_valid,
    output logic [63:0] early_bytes,
    output logic [63:0] early_prev,
    output logic [11:0] early_blk,
    output logic        early_shift,
    output logic        early_last,
    output logic [2:0]  early_n,
    output logic [63:0] m_axis_rx_tdata,
    output logic [7:0]  m_axis_rx_tkeep,
    output logic        m_axis_rx_tvalid,
    output logic        m_axis_rx_tlast,
    output logic        m_axis_rx_tuser,
    output logic        fcs_valid,
    output logic        fcs_bad,

    input  wire  [63:0] s_axis_tx_tdata,
    input  wire  [7:0]  s_axis_tx_tkeep,
    input  wire         s_axis_tx_tvalid,
    output logic        s_axis_tx_tready,
    input  wire         s_axis_tx_tlast,
    input  wire         s_axis_tx_tuser,
    input  wire         s_axis_tx_tstart,
    output logic        tx_start_ready,
    output logic        tx_started,
    output logic        tx_aborted
);

    eth_rx_ll #(.CDC_DEPTH(CDC_DEPTH), .SYNC_STAGES(SYNC_STAGES)) rx_i (
        .rx_clk(rx_clk), .rx_rst(rx_rst), .serdes_rx_data(serdes_rx_data),
        .clk(clk), .rst(rst), .block_lock(block_lock), .cdc_overflow(cdc_overflow),
        .sof(sof), .bad_block(bad_block),
        .early_valid(early_valid), .early_bytes(early_bytes), .early_prev(early_prev),
        .early_blk(early_blk), .early_shift(early_shift), .early_last(early_last), .early_n(early_n),
        .m_axis_tdata(m_axis_rx_tdata), .m_axis_tkeep(m_axis_rx_tkeep),
        .m_axis_tvalid(m_axis_rx_tvalid), .m_axis_tlast(m_axis_rx_tlast),
        .m_axis_tuser(m_axis_rx_tuser), .fcs_valid(fcs_valid), .fcs_bad(fcs_bad)
    );

    eth_tx_ll tx_i (
        .clk(clk), .rst(rst),
        .s_axis_tdata(s_axis_tx_tdata), .s_axis_tkeep(s_axis_tx_tkeep),
        .s_axis_tvalid(s_axis_tx_tvalid), .s_axis_tready(s_axis_tx_tready),
        .s_axis_tlast(s_axis_tx_tlast), .s_axis_tuser(s_axis_tx_tuser),
        .s_axis_tstart(s_axis_tx_tstart), .start_ready(tx_start_ready), .started(tx_started),
        .aborted(tx_aborted), .serdes_tx_data(serdes_tx_data)
    );

endmodule

`default_nettype wire
