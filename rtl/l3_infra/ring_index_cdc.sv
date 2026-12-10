// Carries a ring index that the other clock domain may advance by many steps at once (a reader's
// consumer index, written by the host) into this clock domain without ever showing a value it
// never had.
//
// In src_clk a follower steps one count per cycle towards src_index, so the crossing only ever
// sees a counter that moves by one, which a Gray-code crossing (bsp_cdc_gray_count) carries
// safely. dst_index can lag src_index by its distance plus the crossing time, which for a
// consumer index only delays freeing slots. src_index must only move forward (modulo 2^W).
// Parameters : W (index width)
// Latency    : the distance in src_clk cycles, plus about 3 dst_clk cycles
// Back-press.: none
// Resources  : 4 x W flip-flops
// Constraints: as bsp_cdc_gray_count (max delay of one src_clk period on the Gray bits)

`default_nettype none

module ring_index_cdc #(
    parameter int unsigned W = 8
) (
    input  wire          src_clk,
    input  wire          src_rst,
    input  wire  [W-1:0] src_index,
    input  wire          dst_clk,
    output logic [W-1:0] dst_index
);

    logic [W-1:0] follow;

    always_ff @(posedge src_clk) begin
        if (follow != src_index) follow <= follow + 1'b1;
        if (src_rst) follow <= '0;
    end

    bsp_cdc_gray_count #(.WIDTH(W)) cdc_i (
        .src_clk(src_clk), .src_count(follow), .dst_clk(dst_clk), .dst_count(dst_index)
    );

endmodule

`default_nettype wire
