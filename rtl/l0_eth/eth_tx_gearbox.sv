// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP lib/rtl/bsp_baser_tx_gearbox.sv, reduced to the 64-bit datapath.
//
// 66-bit 10GBASE-R blocks to raw 64-bit transceiver words (bit 0 transmitted first).
// One word leaves every cycle; a block is taken on 32 of every 33 cycles. in_ready is low on the
// 33rd, and the upstream pipeline must present a new block whenever it is high (use it as the
// clock enable of the whole transmit path).
// Parameters : none
// Latency    : a block taken at a rising edge starts leaving in the word registered at that edge
// Back-press.: in_ready, 1 cycle in 33
// Resources  : about 135 flip-flops

`default_nettype none

module eth_tx_gearbox (
    input  wire         clk,
    input  wire         rst,
    input  wire  [1:0]  in_header,
    input  wire  [63:0] in_payload,
    output logic        in_ready,
    output logic [63:0] out_data
);

    logic [127:0] buffer;   // bits not yet sent, oldest at bit 0
    logic [6:0]   count;    // valid bits in buffer: 0, 2, ..., 64

    assign in_ready = count != 7'd64;

    always_ff @(posedge clk) begin
        logic [127:0] merged;
        merged = buffer;
        if (in_ready) merged = buffer | (128'({in_payload, in_header}) << count);
        out_data <= merged[63:0];
        buffer   <= {64'd0, merged[127:64]};
        count    <= in_ready ? count + 7'd2 : '0;
        if (rst) begin
            buffer <= '0;
            count  <= '0;
        end
    end

endmodule

`default_nettype wire
