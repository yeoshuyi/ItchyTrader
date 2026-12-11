// Test harness: field_stamp set up for a TCP order frame (Ethernet, IPv4 without options, TCP
// without options, then SoupBinTCP and an OUCH message): the IP ID, SEQ, ACK and the 14-byte Order
// Token, under the IPv4 header checksum and the TCP checksum.

`default_nettype none

module field_stamp_tcp (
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
    input  wire  [3:0]        stamp_en,
    input  wire  [3:0][127:0] new_value,
    input  wire  [3:0][127:0] old_value
);

    field_stamp #(
        .N(4), .M(2),
        .FIELD_OFF('{0: 16'd18, 1: 16'd38, 2: 16'd42, 3: 16'd58}),
        .FIELD_W('{0: 5'd2, 1: 5'd4, 2: 5'd4, 3: 5'd14}),
        .CS_OFF('{0: 16'd24, 1: 16'd50}),
        .CS_START('{0: 16'd14, 1: 16'd34}),
        .CS_COVERS('{0: 4'b0001, 1: 4'b1110})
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
