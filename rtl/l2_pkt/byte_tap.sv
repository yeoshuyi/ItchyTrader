// Latches N fields of a message from a frame's blocks, at offsets chosen at run time from SETS
// offset sets (for example, one per message type).
//
// ref_valid gives a message: ref_pos, the frame index of its first byte; ref_len, its length; and
// sel, the offset set. Field i is then armed at ref_pos + OFFS[sel][i] if the set has it (an offset
// of -1 means it doesn't) and it lies inside the message; present shows the fields armed by the
// last ref_valid. Each field is a byte_tap_field (WIDTHS[i] bytes): valid[i] pulses with value[i]
// (right-aligned) the cycle after the block holding its last byte, or missed[i] if a byte had gone
// by. A new ref_valid re-arms every field; a field of the previous message that hasn't completed by
// then is dropped. The blocks are as for byte_tap_field (aligned stream or the early view), and
// ref_valid comes once the message's frame has begun.
// Parameters : N (fields, up to 16), SETS (offset sets, up to 16), WIDTHS[i] (field i's bytes,
//              1..8), OFFS[s][i] (field i's offset from the message's first byte in set s, signed
//              16 bits, or -1). Both are packed with room for 16, so a generator can fill them.
// Latency    : 1 cycle from the block holding a field's last byte to its valid
// Back-press.: none
// Resources  : N byte_tap_field, an offset table

`default_nettype none

module byte_tap #(
    parameter int unsigned N = 2,
    parameter int unsigned SETS = 2,
    parameter logic [15:0][3:0]        WIDTHS = '{default: 4'd1},
    parameter logic [15:0][15:0][15:0] OFFS   = '{default: '{default: 16'hFFFF}},
    localparam int unsigned SW = SETS > 1 ? $clog2(SETS) : 1
) (
    input  wire                     clk,
    input  wire                     rst,

    input  wire                     blk_valid,
    input  wire  [63:0]             blk,
    input  wire  signed [16:0]      blk_idx,

    input  wire                     ref_valid,
    input  wire  signed [16:0]      ref_pos,
    input  wire  [15:0]             ref_len,
    input  wire  [SW-1:0]           sel,

    output logic [N-1:0]            present,
    output logic [N-1:0]            valid,
    output logic [N-1:0][63:0]      value,
    output logic [N-1:0]            missed
);

    if (N < 1 || N > 16 || SETS < 1 || SETS > 16) begin : g_bad_size
        $error("byte_tap: N and SETS must be 1..16");
    end

    for (genvar i = 0; i < N; i++) begin : g_field
        localparam int unsigned FW = int'(WIDTHS[i]);
        if (FW < 1 || FW > 8) begin : g_bad
            $error("byte_tap: field widths must be 1..8");
        end

        // The field's offset in the selected set; -1 (or a selector past the table): absent.
        int off;
        always_comb begin
            off = -1;
            for (int unsigned s = 0; s < SETS; s++) begin
                if (sel == SW'(s)) off = int'($signed(OFFS[s][i]));
            end
        end
        wire fits   = off >= 0 && off + int'(FW) <= int'({1'b0, ref_len});
        wire arm    = ref_valid && fits;

        logic [8*FW-1:0] v;
        byte_tap_field #(.W(FW)) field_i (
            .clk(clk), .rst(rst), .blk_valid(blk_valid), .blk(blk), .blk_idx(blk_idx),
            .arm(arm), .pos(ref_pos + 17'(off)), .cancel(ref_valid && !fits), .valid(valid[i]),
            .value(v),
            .missed(missed[i])
        );
        assign value[i] = 64'(v);

        always_ff @(posedge clk) begin
            if (ref_valid) present[i] <= fits;
            if (rst) present[i] <= 1'b0;
        end
    end

endmodule

`default_nettype wire
