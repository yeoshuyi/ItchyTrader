// Carries a multi-bit value that holds still into another clock domain: a two-flop synchroniser
// per bit.
//
// The bits are not sampled together, so q is only meaningful once d has been stable for at least
// three dst_clk cycles; while d changes, q may briefly show a mix of old and new bits. Use it for
// settings, and for results read only while their source is frozen.
// Parameters : W (width)
// Latency    : 2 to 3 dst_clk cycles
// Back-press.: none
// Resources  : 2 x W flip-flops
// Constraints: the source clock and dst_clk are asynchronous; d -> the first stage needs no timing
//              beyond the synchronisers' own placement

`default_nettype none

module cdc_hold_bus #(
    parameter int unsigned W = 8
) (
    input  wire          dst_clk,
    input  wire  [W-1:0] d,
    output logic [W-1:0] q
);

    (* ASYNC_REG = "TRUE" *) logic [W-1:0] meta = '0;
    (* ASYNC_REG = "TRUE" *) logic [W-1:0] sync = '0;

    always_ff @(posedge dst_clk) begin
        meta <= d;
        sync <= meta;
    end

    assign q = sync;

endmodule

`default_nettype wire
