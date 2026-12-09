// AXI4-Lite slave front end for register blocks: turns AXI-Lite transactions into one-cycle
// register reads and writes.
//
// Writes: the AW and W channels are accepted independently; once both have arrived, reg_wr pulses
// for one cycle with the address, data and strobes, and the B response follows in the same edge
// (SLVERR when the block flags reg_werr for that address). Reads: after the AR handshake, reg_rd
// pulses for one cycle and reg_rdata / reg_rerr are sampled in that cycle into the R channel.
// Addresses are passed word-aligned (bits [1:0] zero). One write and one read can be in flight at
// once; the next one is accepted after the response handshake.
// Parameters : AW (byte address bits decoded by the block)
// Latency    : read: R valid 2 cycles after the AR handshake cycle; write: reg_wr 1 cycle after
//              the later of the AW and W handshake cycles, B valid 1 cycle after reg_wr
// Back-press.: AW/W/AR ready are low while a response is waiting for its ready
// Resources  : about 2 x AW + 75 flip-flops

`default_nettype none

module csr_axil #(
    parameter int unsigned AW = 8
) (
    input  wire           clk,
    input  wire           rst,

    input  wire  [AW-1:0] s_axil_awaddr,
    input  wire           s_axil_awvalid,
    output logic          s_axil_awready,
    input  wire  [31:0]   s_axil_wdata,
    input  wire  [3:0]    s_axil_wstrb,
    input  wire           s_axil_wvalid,
    output logic          s_axil_wready,
    output logic [1:0]    s_axil_bresp,
    output logic          s_axil_bvalid,
    input  wire           s_axil_bready,
    input  wire  [AW-1:0] s_axil_araddr,
    input  wire           s_axil_arvalid,
    output logic          s_axil_arready,
    output logic [31:0]   s_axil_rdata,
    output logic [1:0]    s_axil_rresp,
    output logic          s_axil_rvalid,
    input  wire           s_axil_rready,

    output logic          reg_wr,
    output logic [AW-1:0] reg_waddr,
    output logic [31:0]   reg_wdata,
    output logic [3:0]    reg_wstrb,
    input  wire           reg_werr,
    output logic          reg_rd,
    output logic [AW-1:0] reg_raddr,
    input  wire  [31:0]   reg_rdata,
    input  wire           reg_rerr
);

    localparam logic [1:0] OKAY   = 2'b00;
    localparam logic [1:0] SLVERR = 2'b10;

    logic aw_held, w_held, ar_held;

    assign s_axil_awready = !aw_held && !s_axil_bvalid;
    assign s_axil_wready  = !w_held && !s_axil_bvalid;
    assign s_axil_arready = !ar_held && !s_axil_rvalid;
    assign reg_wr         = aw_held && w_held;
    assign reg_rd         = ar_held;

    always_ff @(posedge clk) begin
        if (s_axil_awvalid && s_axil_awready) begin
            aw_held   <= 1'b1;
            reg_waddr <= {s_axil_awaddr[AW-1:2], 2'b00};
        end
        if (s_axil_wvalid && s_axil_wready) begin
            w_held    <= 1'b1;
            reg_wdata <= s_axil_wdata;
            reg_wstrb <= s_axil_wstrb;
        end
        if (reg_wr) begin
            aw_held       <= 1'b0;
            w_held        <= 1'b0;
            s_axil_bvalid <= 1'b1;
            s_axil_bresp  <= reg_werr ? SLVERR : OKAY;
        end else if (s_axil_bready) begin
            s_axil_bvalid <= 1'b0;
        end

        if (s_axil_arvalid && s_axil_arready) begin
            ar_held   <= 1'b1;
            reg_raddr <= {s_axil_araddr[AW-1:2], 2'b00};
        end
        if (reg_rd) begin
            ar_held       <= 1'b0;
            s_axil_rvalid <= 1'b1;
            s_axil_rdata  <= reg_rdata;
            s_axil_rresp  <= reg_rerr ? SLVERR : OKAY;
        end else if (s_axil_rready) begin
            s_axil_rvalid <= 1'b0;
        end

        if (rst) begin
            aw_held       <= 1'b0;
            w_held        <= 1'b0;
            ar_held       <= 1'b0;
            s_axil_bvalid <= 1'b0;
            s_axil_rvalid <= 1'b0;
        end
    end

    wire unused_ok = &{1'b0, s_axil_awaddr[1:0], s_axil_araddr[1:0], 1'b0};

endmodule

`default_nettype wire
