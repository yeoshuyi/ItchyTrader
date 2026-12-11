// Test harness: byte_tap with an offset table shaped like ITCH's: four fields (1, 4, 8 and 2
// bytes) in three message layouts, each without one of them.

`default_nettype none

module byte_tap_itchlike (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 blk_valid,
    input  wire  [63:0]         blk,
    input  wire  signed [16:0]  blk_idx,
    input  wire                 ref_valid,
    input  wire  signed [16:0]  ref_pos,
    input  wire  [15:0]         ref_len,
    input  wire  [1:0]          sel,
    output logic [3:0]          present,
    output logic [3:0]          valid,
    output logic [3:0][63:0]    value,
    output logic [3:0]          missed
);

    byte_tap #(
        .N(4), .SETS(3),
        .WIDTHS('{0: 4'd1, 1: 4'd4, 2: 4'd8, 3: 4'd2, default: 4'd1}),
        .OFFS('{
            0: '{0: 16'd0, 1: 16'd1, 2: 16'd5, default: 16'hFFFF},
            1: '{0: 16'd0, 2: 16'd1, 3: 16'd9, default: 16'hFFFF},
            2: '{0: 16'd0, 1: 16'd3, 3: 16'd13, default: 16'hFFFF},
            default: '{default: 16'hFFFF}
        })
    ) tap_i (
        .clk(clk), .rst(rst), .blk_valid(blk_valid), .blk(blk), .blk_idx(blk_idx),
        .ref_valid(ref_valid), .ref_pos(ref_pos), .ref_len(ref_len), .sel(sel),
        .present(present), .valid(valid), .value(value), .missed(missed)
    );

endmodule

`default_nettype wire
