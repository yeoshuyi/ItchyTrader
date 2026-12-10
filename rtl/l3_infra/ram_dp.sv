// Simple dual-port RAM with independent clocks: one write port, one registered read port.
//
// For data written on one side of a clock crossing and read on the other (rings the host drains).
// Reading an address in the cycle it is written gives the old or the new data; readers only read
// what a crossed index says is complete.
// Parameters : W (bits per word), DEPTH (words), BLOCK (1: block RAM, 0: distributed RAM)
// Latency    : rd_data 1 rd_clk cycle after rd_en
// Back-press.: none
// Resources  : DEPTH x W bits of block or distributed RAM

`default_nettype none

module ram_dp #(
    parameter int unsigned W     = 64,
    parameter int unsigned DEPTH = 1024,
    parameter bit          BLOCK = 1'b1
) (
    input  wire                     wr_clk,
    input  wire                     wr_en,
    input  wire  [$clog2(DEPTH)-1:0] wr_addr,
    input  wire  [W-1:0]            wr_data,

    input  wire                     rd_clk,
    input  wire                     rd_en,
    input  wire  [$clog2(DEPTH)-1:0] rd_addr,
    output logic [W-1:0]            rd_data
);

    if (BLOCK) begin : g_block
        (* ram_style = "block" *) logic [W-1:0] mem [DEPTH];
        always_ff @(posedge wr_clk) if (wr_en) mem[wr_addr] <= wr_data;
        always_ff @(posedge rd_clk) if (rd_en) rd_data <= mem[rd_addr];
    end else begin : g_distributed
        (* ram_style = "distributed" *) logic [W-1:0] mem [DEPTH];
        always_ff @(posedge wr_clk) if (wr_en) mem[wr_addr] <= wr_data;
        always_ff @(posedge rd_clk) if (rd_en) rd_data <= mem[rd_addr];
    end

endmodule

`default_nettype wire
