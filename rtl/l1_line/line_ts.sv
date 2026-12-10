// Frame start timestamps: stamps every frame on a stream with the time it started on the line.
//
// The stamp is the time base (`now`, from ts_counter) at one of two moments:
//   USE_MARK = 0: the frame's first beat (its handshake, tvalid && tready);
//   USE_MARK = 1: the last `mark` pulse before the first beat. Point `mark` at the MAC's start-block
//                 event (receive sof, transmit started), which comes before the first data beat, so
//                 the stamp is the frame's true start on the line rather than when its data left.
// ts_sof is valid with the first beat (first = 1) and stays valid to the end of the frame.
// Requires (USE_MARK = 1): a frame's mark comes after the previous frame's first beat and no later
// than its own first beat; the receive and transmit MACs give one start event per frame.
// Parameters : TS_W (time base width), USE_MARK
// Latency    : 0 cycles (ts_sof and first are combinational with the first beat)
// Back-press.: none; follows the stream's own tvalid and tready
// Resources  : 2 x TS_W flip-flops, one in-frame flag

`default_nettype none

module line_ts #(
    parameter int unsigned TS_W     = 64,
    parameter bit          USE_MARK = 1'b0
) (
    input  wire             clk,
    input  wire             rst,
    input  wire  [TS_W-1:0] now,
    input  wire             mark,

    input  wire             tvalid,
    input  wire             tready,
    input  wire             tlast,

    output logic            first,     // this beat is the first of a frame
    output logic [TS_W-1:0] ts_sof     // the frame's stamp, valid from its first beat to its last
);

    logic            in_frame;
    logic [TS_W-1:0] marked, held;

    wire beat = tvalid && tready;
    wire [TS_W-1:0] stamp = USE_MARK && !mark ? marked : now;  // a mark with the first beat: now

    assign first  = tvalid && !in_frame;
    assign ts_sof = first ? stamp : held;

    always_ff @(posedge clk) begin
        if (mark) marked <= now;
        if (beat) begin
            in_frame <= !tlast;
            if (!in_frame) held <= stamp;
        end
        if (rst) in_frame <= 1'b0;
    end

endmodule

`default_nettype wire
