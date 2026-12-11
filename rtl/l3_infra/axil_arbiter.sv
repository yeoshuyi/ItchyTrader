// Several AXI4-Lite masters onto one AXI4-Lite slave, one transaction at a time, taking turns.
//
// A master asks with a write or read address. Grants go round, starting after the master served
// last; a master asking for both goes with its write first. The granted transaction's channels pass
// straight through: a write's address and data (in either order) and its response, or a read's
// address and data. The next grant follows the response. Each master therefore has at most one
// transaction in flight and sees its responses in order.
// Parameters : MASTERS (at least 1), ADDR_W
// Latency    : none added inside a transaction; one cycle to grant
// Back-press.: a master waits while another's transaction is in flight
// Resources  : a grant register, three flags and the channel multiplexers

`default_nettype none

module axil_arbiter #(
    parameter int unsigned MASTERS = 2,
    parameter int unsigned ADDR_W  = 32,
    localparam int unsigned GW     = MASTERS > 1 ? $clog2(MASTERS) : 1
) (
    input  wire                     clk,
    input  wire                     rst,

    input  wire  [MASTERS*ADDR_W-1:0] s_axil_awaddr,
    input  wire  [MASTERS-1:0]      s_axil_awvalid,
    output logic [MASTERS-1:0]      s_axil_awready,
    input  wire  [MASTERS*32-1:0]   s_axil_wdata,
    input  wire  [MASTERS*4-1:0]    s_axil_wstrb,
    input  wire  [MASTERS-1:0]      s_axil_wvalid,
    output logic [MASTERS-1:0]      s_axil_wready,
    output logic [MASTERS*2-1:0]    s_axil_bresp,
    output logic [MASTERS-1:0]      s_axil_bvalid,
    input  wire  [MASTERS-1:0]      s_axil_bready,
    input  wire  [MASTERS*ADDR_W-1:0] s_axil_araddr,
    input  wire  [MASTERS-1:0]      s_axil_arvalid,
    output logic [MASTERS-1:0]      s_axil_arready,
    output logic [MASTERS*32-1:0]   s_axil_rdata,
    output logic [MASTERS*2-1:0]    s_axil_rresp,
    output logic [MASTERS-1:0]      s_axil_rvalid,
    input  wire  [MASTERS-1:0]      s_axil_rready,

    output logic [ADDR_W-1:0]       m_axil_awaddr,
    output logic                    m_axil_awvalid,
    input  wire                     m_axil_awready,
    output logic [31:0]             m_axil_wdata,
    output logic [3:0]              m_axil_wstrb,
    output logic                    m_axil_wvalid,
    input  wire                     m_axil_wready,
    input  wire  [1:0]              m_axil_bresp,
    input  wire                     m_axil_bvalid,
    output logic                    m_axil_bready,
    output logic [ADDR_W-1:0]       m_axil_araddr,
    output logic                    m_axil_arvalid,
    input  wire                     m_axil_arready,
    input  wire  [31:0]             m_axil_rdata,
    input  wire  [1:0]              m_axil_rresp,
    input  wire                     m_axil_rvalid,
    output logic                    m_axil_rready
);

    logic          busy, writing, a_done, w_done;
    logic [GW-1:0] grant, last, pick;
    logic          found;

    // The next master to grant: the first asking, counting round from the one after `last`.
    always_comb begin
        pick  = last;
        found = 1'b0;
        for (int unsigned k = 1; k <= MASTERS; k++) begin
            int unsigned i;
            i = int'(last) + k;
            if (i >= MASTERS) i -= MASTERS;
            if (!found && (s_axil_awvalid[i] || s_axil_arvalid[i])) begin
                pick  = GW'(i);
                found = 1'b1;
            end
        end
    end

    always_comb begin
        s_axil_awready = '0;
        s_axil_wready  = '0;
        s_axil_bvalid  = '0;
        s_axil_arready = '0;
        s_axil_rvalid  = '0;
        s_axil_bresp   = {MASTERS{m_axil_bresp}};
        s_axil_rresp   = {MASTERS{m_axil_rresp}};
        s_axil_rdata   = {MASTERS{m_axil_rdata}};

        m_axil_awaddr  = s_axil_awaddr[grant*ADDR_W +: ADDR_W];
        m_axil_wdata   = s_axil_wdata[grant*32 +: 32];
        m_axil_wstrb   = s_axil_wstrb[grant*4 +: 4];
        m_axil_araddr  = s_axil_araddr[grant*ADDR_W +: ADDR_W];
        m_axil_awvalid = busy && writing && !a_done && s_axil_awvalid[grant];
        m_axil_wvalid  = busy && writing && !w_done && s_axil_wvalid[grant];
        m_axil_bready  = busy && writing && s_axil_bready[grant];
        m_axil_arvalid = busy && !writing && !a_done && s_axil_arvalid[grant];
        m_axil_rready  = busy && !writing && s_axil_rready[grant];

        if (busy && writing) begin
            s_axil_awready[grant] = m_axil_awready && !a_done;
            s_axil_wready[grant]  = m_axil_wready && !w_done;
            s_axil_bvalid[grant]  = m_axil_bvalid;
        end
        if (busy && !writing) begin
            s_axil_arready[grant] = m_axil_arready && !a_done;
            s_axil_rvalid[grant]  = m_axil_rvalid;
        end
    end

    always_ff @(posedge clk) begin
        if (!busy) begin
            if (found) begin
                busy    <= 1'b1;
                grant   <= pick;
                last    <= pick;
                writing <= s_axil_awvalid[pick];
                a_done  <= 1'b0;
                w_done  <= 1'b0;
            end
        end else begin
            if (m_axil_awvalid && m_axil_awready) a_done <= 1'b1;
            if (m_axil_arvalid && m_axil_arready) a_done <= 1'b1;
            if (m_axil_wvalid && m_axil_wready)   w_done <= 1'b1;
            if ((m_axil_bvalid && m_axil_bready) || (m_axil_rvalid && m_axil_rready)) busy <= 1'b0;
        end
        if (rst) begin
            busy  <= 1'b0;
            last  <= GW'(MASTERS - 1);
            grant <= '0;
        end
    end

endmodule

`default_nettype wire
