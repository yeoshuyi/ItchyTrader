// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP lib/rtl/bsp_baser_rx_gearbox.sv, reduced to the 64-bit datapath.
//
// Raw 64-bit transceiver words (bit 0 received first) to 66-bit 10GBASE-R blocks.
// A block is output on 32 of every 33 cycles. A pulse on slip drops one received bit, moving the
// block boundary by one bit; block lock uses it to find the sync headers.
// Parameters : none (10GBASE-R, 64-bit transceiver interface at 161.13 MHz)
// Latency    : 1 cycle from the word that completes a block to out_valid with that block
// Back-press.: none; out_valid is low one cycle in 33
// Resources  : about 130 + 8 flip-flops, a 130-bit shifter

`default_nettype none

module eth_rx_gearbox (
    input  wire         clk,
    input  wire         rst,
    input  wire  [63:0] in_data,
    input  wire         slip,
    output logic [1:0]  out_header,
    output logic [63:0] out_payload,
    output logic        out_valid
);

    localparam int unsigned BLOCK_W = 66;
    localparam int unsigned BUF_W   = BLOCK_W + 64;
    localparam int unsigned CNT_W   = 8;

    logic [BUF_W-1:0] buffer;   // received bits not yet output, oldest at bit 0
    logic [CNT_W-1:0] count;    // valid bits in buffer, always < BLOCK_W between cycles

    always_ff @(posedge clk) begin
        logic [BUF_W-1:0] merged;
        logic [CNT_W-1:0] total;
        merged = buffer | (BUF_W'(in_data) << count);
        total  = count + CNT_W'(64);
        if (slip) begin
            merged = merged >> 1;
            total  = total - 1'b1;
        end
        out_valid                 <= total >= CNT_W'(BLOCK_W);
        {out_payload, out_header} <= merged[BLOCK_W-1:0];
        if (total >= CNT_W'(BLOCK_W)) begin
            buffer <= merged >> BLOCK_W;
            count  <= total - CNT_W'(BLOCK_W);
        end else begin
            buffer <= merged;
            count  <= total;
        end
        if (rst) begin
            buffer    <= '0;
            count     <= '0;
            out_valid <= 1'b0;
        end
    end

endmodule

`default_nettype wire
