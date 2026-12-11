// Test harness: field_stamp with fields at odd distances from the start of the one checksum they
// are under: 3, 5 and 16 bytes at frame bytes 19, 33 and 47; the checksum at 24 covers byte 14 on.

`default_nettype none

module field_stamp_odd (
    input  wire               clk,
    input  wire               rst,
    input  wire  [63:0]       s_axis_tdata,
    input  wire  [7:0]        s_axis_tkeep,
    input  wire               s_axis_tvalid,
    output logic              s_axis_tready,
    input  wire               s_axis_tlast,
    output logic [63:0]       m_axis_tdata,
    output logic [7:0]        m_axis_tkeep,
    output logic              m_axis_tvalid,
    input  wire               m_axis_tready,
    output logic              m_axis_tlast,
    input  wire  [2:0]        stamp_en,
    input  wire  [2:0][127:0] new_value,
    input  wire  [2:0][127:0] old_value
);

    field_stamp #(
        .N(3), .M(1),
        .FIELD_OFF('{0: 16'd19, 1: 16'd33, 2: 16'd47, default: 16'd8}),
        .FIELD_W('{0: 5'd3, 1: 5'd5, 2: 5'd16, default: 5'd1}),
        .CS_OFF('{0: 16'd24, default: 16'd16}),
        .CS_START('{0: 16'd14, default: 16'd0}),
        .CS_COVERS('{0: 4'b0111, default: 4'b0000})
    ) stamp_i (
        .clk(clk), .rst(rst),
        .s_axis_tdata(s_axis_tdata), .s_axis_tkeep(s_axis_tkeep), .s_axis_tvalid(s_axis_tvalid),
        .s_axis_tready(s_axis_tready), .s_axis_tlast(s_axis_tlast),
        .m_axis_tdata(m_axis_tdata), .m_axis_tkeep(m_axis_tkeep), .m_axis_tvalid(m_axis_tvalid),
        .m_axis_tready(m_axis_tready), .m_axis_tlast(m_axis_tlast),
        .stamp_en(stamp_en), .new_value(new_value), .old_value(old_value)
    );

endmodule

`default_nettype wire
