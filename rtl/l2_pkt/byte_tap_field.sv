// Latches one field of W bytes from a frame as its bytes go by.
//
// The frame arrives as 8-byte blocks with the frame index of their lane 0 (blk_idx: 8k for the
// aligned stream; 8k - 4 in the deframer's early view of a frame that starts in lane 4, whose
// first block then holds frame bytes in lanes 4..7 only). arm, with pos (the frame index of the
// field's first byte), starts a capture from the next cycle. The tap keeps the last two blocks it
// saw, so the field's bytes may be in the block on the bus when arm comes, in the block before it,
// or later, and a capture completes even if no block follows (the end of a frame). Each byte is
// taken from the block on the bus or from the two the tap keeps. A new arm replaces one in
// progress, and cancel drops it.
// valid pulses with value (byte pos in the most significant byte) the cycle after the block that
// brought the field's last byte, and value holds until the next arm. missed pulses instead if a
// byte had gone by before the tap could take it (more than one block before the one on the bus
// when arm came), and the capture stops. Blocks may have gaps; within a frame blk_idx rises by 8
// from block to block. arm comes once the field's frame has begun (its first block has arrived),
// so that the blocks the tap keeps are that frame's.
// Parameters : W (field bytes, 1..8)
// Latency    : 1 cycle from the block holding the field's last byte to valid
// Back-press.: none
// Resources  : about 8 x W + 2 x 17 + 130 flip-flops

`default_nettype none

module byte_tap_field #(
    parameter int unsigned W = 4
) (
    input  wire                     clk,
    input  wire                     rst,

    input  wire                     blk_valid,
    input  wire  [63:0]             blk,       // frame byte blk_idx + i in bits [8i +: 8]
    input  wire  signed [16:0]      blk_idx,

    input  wire                     arm,
    input  wire  signed [16:0]      pos,
    input  wire                     cancel,

    output logic                    valid,
    output logic [8*W-1:0]          value,
    output logic                    missed
);

    if (W < 1 || W > 8) begin : g_bad
        $error("byte_tap_field: W must be 1..8");
    end

    typedef logic signed [16:0] idx_t;

    logic          armed;
    idx_t          pos_q;
    logic [W-1:0]  got;
    logic [63:0]   last, prev;  // the last two blocks seen
    idx_t          last_idx;    // the frame index of the last one's lane 0
    logic [1:0]    seen;        // how many of them there are (up to 2)

    logic [W-1:0]  take, lost;
    logic [W-1:0][7:0] byte_now;

    always_comb begin
        idx_t r_bus, r_last;
        r_bus  = pos_q - blk_idx;   // the field's first byte, relative to the block on the bus
        r_last = pos_q - last_idx;  // and to the last block kept
        for (int unsigned k = 0; k < W; k++) begin
            idx_t a, b;
            logic on_bus, in_last, in_prev;
            a           = r_bus + idx_t'(k);
            b           = r_last + idx_t'(k);
            on_bus      = blk_valid && a >= 0 && a < 8;
            in_last     = seen != 2'd0 && b >= 0 && b < 8;
            in_prev     = seen == 2'd2 && b >= -8 && b < 0;
            byte_now[k] = on_bus ? blk[8*a[2:0] +: 8] : in_last ? last[8*b[2:0] +: 8]
                                                       : prev[8*b[2:0] +: 8];
            take[k]     = armed && !got[k] && (on_bus || in_last || in_prev);
            lost[k]     = armed && !got[k] && !take[k] && b < -8;
        end
    end

    wire done = armed && &(got | take) && lost == '0;

    always_ff @(posedge clk) begin
        valid  <= 1'b0;
        missed <= 1'b0;
        if (blk_valid) begin
            prev     <= last;
            last     <= blk;
            last_idx <= blk_idx;
            if (seen != 2'd2) seen <= seen + 2'd1;
        end
        if (armed) begin
            for (int unsigned k = 0; k < W; k++) begin
                if (take[k]) value[8*(W-1-k) +: 8] <= byte_now[k];
            end
            got <= got | take;
            if (lost != '0) begin
                armed  <= 1'b0;
                missed <= 1'b1;
            end else if (done) begin
                armed <= 1'b0;
                valid <= 1'b1;
            end
        end
        if (cancel) armed <= 1'b0;
        if (arm) begin
            armed <= 1'b1;
            pos_q <= pos;
            got   <= '0;
        end
        if (rst) begin
            armed  <= 1'b0;
            seen   <= '0;
            valid  <= 1'b0;
            missed <= 1'b0;
        end
    end

endmodule

`default_nettype wire
