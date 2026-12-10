// Low-latency 10GBASE-R transmit path: AXI4-Stream frames to raw transceiver words.
//
//   eth_tx_frame (combinational blocks) -> eth_tx_scramble (the one data register) -> eth_tx_gearbox
// The gearbox's in_ready is the clock enable of the whole path, so tready drops 1 cycle in 33.
// With s_axis_tstart the start block is registered in the same cycle as the hot path's fire, and
// beat 0 follows one cycle later; see eth_tx_frame.
// Parameters : none
// Latency    : beat (or tstart) -> its block in the scrambler register: 1 cycle; that block's first
//              bits are in the next transceiver word registered by the gearbox: 1 more, or 2 when
//              a gearbox pause falls between
// Back-press.: tready (see eth_tx_frame), including the gearbox pause
// Resources  : see the submodules

`default_nettype none

module eth_tx_ll (
    input  wire         clk,
    input  wire         rst,

    input  wire  [63:0] s_axis_tdata,
    input  wire  [7:0]  s_axis_tkeep,
    input  wire         s_axis_tvalid,
    output logic        s_axis_tready,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tuser,
    input  wire         s_axis_tstart,
    output logic        start_ready,
    output logic        started,
    output logic        aborted,

    output logic [63:0] serdes_tx_data
);

    logic        en;
    logic [1:0]  blk_header, scr_header;
    logic [63:0] blk_payload, scr_payload;

    eth_tx_frame frame_i (
        .clk(clk), .rst(rst), .en(en),
        .s_axis_tdata(s_axis_tdata), .s_axis_tkeep(s_axis_tkeep), .s_axis_tvalid(s_axis_tvalid),
        .s_axis_tready(s_axis_tready), .s_axis_tlast(s_axis_tlast), .s_axis_tuser(s_axis_tuser),
        .s_axis_tstart(s_axis_tstart), .start_ready(start_ready), .started(started),
        .blk_header(blk_header), .blk_payload(blk_payload), .aborted(aborted)
    );

    eth_tx_scramble scramble_i (
        .clk(clk), .rst(rst), .en(en),
        .in_header(blk_header), .in_payload(blk_payload),
        .out_header(scr_header), .out_payload(scr_payload)
    );

    eth_tx_gearbox gearbox_i (
        .clk(clk), .rst(rst), .in_header(scr_header), .in_payload(scr_payload),
        .in_ready(en), .out_data(serdes_tx_data)
    );

endmodule

`default_nettype wire
