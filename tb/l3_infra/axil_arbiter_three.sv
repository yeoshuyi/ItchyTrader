// Test harness: axil_arbiter with three masters, each on its own prefixed AXI-Lite port, so the
// testbench can drive them with independent masters.

`default_nettype none

module axil_arbiter_three (
    input  wire         clk,
    input  wire         rst,
`define MASTER_PORTS(n) \
    input  wire  [15:0] s``n``_axil_awaddr, input wire s``n``_axil_awvalid, output logic s``n``_axil_awready, \
    input  wire  [31:0] s``n``_axil_wdata, input wire [3:0] s``n``_axil_wstrb, \
    input  wire         s``n``_axil_wvalid, output logic s``n``_axil_wready, \
    output logic [1:0]  s``n``_axil_bresp, output logic s``n``_axil_bvalid, input wire s``n``_axil_bready, \
    input  wire  [15:0] s``n``_axil_araddr, input wire s``n``_axil_arvalid, output logic s``n``_axil_arready, \
    output logic [31:0] s``n``_axil_rdata, output logic [1:0] s``n``_axil_rresp, \
    output logic        s``n``_axil_rvalid, input wire s``n``_axil_rready,
    `MASTER_PORTS(0)
    `MASTER_PORTS(1)
    `MASTER_PORTS(2)
`undef MASTER_PORTS
    output logic [15:0] m_axil_awaddr,
    output logic        m_axil_awvalid,
    input  wire         m_axil_awready,
    output logic [31:0] m_axil_wdata,
    output logic [3:0]  m_axil_wstrb,
    output logic        m_axil_wvalid,
    input  wire         m_axil_wready,
    input  wire  [1:0]  m_axil_bresp,
    input  wire         m_axil_bvalid,
    output logic        m_axil_bready,
    output logic [15:0] m_axil_araddr,
    output logic        m_axil_arvalid,
    input  wire         m_axil_arready,
    input  wire  [31:0] m_axil_rdata,
    input  wire  [1:0]  m_axil_rresp,
    input  wire         m_axil_rvalid,
    output logic        m_axil_rready
);

    axil_arbiter #(.MASTERS(3), .ADDR_W(16)) arb_i (
        .clk(clk), .rst(rst),
        .s_axil_awaddr({s2_axil_awaddr, s1_axil_awaddr, s0_axil_awaddr}),
        .s_axil_awvalid({s2_axil_awvalid, s1_axil_awvalid, s0_axil_awvalid}),
        .s_axil_awready({s2_axil_awready, s1_axil_awready, s0_axil_awready}),
        .s_axil_wdata({s2_axil_wdata, s1_axil_wdata, s0_axil_wdata}),
        .s_axil_wstrb({s2_axil_wstrb, s1_axil_wstrb, s0_axil_wstrb}),
        .s_axil_wvalid({s2_axil_wvalid, s1_axil_wvalid, s0_axil_wvalid}),
        .s_axil_wready({s2_axil_wready, s1_axil_wready, s0_axil_wready}),
        .s_axil_bresp({s2_axil_bresp, s1_axil_bresp, s0_axil_bresp}),
        .s_axil_bvalid({s2_axil_bvalid, s1_axil_bvalid, s0_axil_bvalid}),
        .s_axil_bready({s2_axil_bready, s1_axil_bready, s0_axil_bready}),
        .s_axil_araddr({s2_axil_araddr, s1_axil_araddr, s0_axil_araddr}),
        .s_axil_arvalid({s2_axil_arvalid, s1_axil_arvalid, s0_axil_arvalid}),
        .s_axil_arready({s2_axil_arready, s1_axil_arready, s0_axil_arready}),
        .s_axil_rdata({s2_axil_rdata, s1_axil_rdata, s0_axil_rdata}),
        .s_axil_rresp({s2_axil_rresp, s1_axil_rresp, s0_axil_rresp}),
        .s_axil_rvalid({s2_axil_rvalid, s1_axil_rvalid, s0_axil_rvalid}),
        .s_axil_rready({s2_axil_rready, s1_axil_rready, s0_axil_rready}),
        .m_axil_awaddr(m_axil_awaddr), .m_axil_awvalid(m_axil_awvalid), .m_axil_awready(m_axil_awready),
        .m_axil_wdata(m_axil_wdata), .m_axil_wstrb(m_axil_wstrb), .m_axil_wvalid(m_axil_wvalid),
        .m_axil_wready(m_axil_wready), .m_axil_bresp(m_axil_bresp), .m_axil_bvalid(m_axil_bvalid),
        .m_axil_bready(m_axil_bready), .m_axil_araddr(m_axil_araddr), .m_axil_arvalid(m_axil_arvalid),
        .m_axil_arready(m_axil_arready), .m_axil_rdata(m_axil_rdata), .m_axil_rresp(m_axil_rresp),
        .m_axil_rvalid(m_axil_rvalid), .m_axil_rready(m_axil_rready)
    );

endmodule

`default_nettype wire
