// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP lib/rtl/bsp_baser_scrambler.sv, reduced to one block per cycle.
//
// 10GBASE-R scrambler, G(x) = 1 + x^39 + x^58 (IEEE 802.3 49.2.6), and the transmit path's data
// register: block assembly in front of it is combinational, so a block leaves this register one
// cycle after its AXI4-Stream beat. Scrambled bit i depends on scrambled bits i-39 and i-58, some
// from this same block, which is two XOR levels deep.
// Parameters : none
// Latency    : 1 cycle (outputs registered, advancing when en is high)
// Back-press.: none; en is the gearbox's in_ready
// Resources  : 124 flip-flops, about 64 LUTs

`default_nettype none

module eth_tx_scramble (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,
    input  wire  [1:0]  in_header,
    input  wire  [63:0] in_payload,
    output logic [1:0]  out_header,
    output logic [63:0] out_payload
);

    logic [57:0] state;   // the last 58 scrambled bits, state[57] most recent
    logic [63:0] scrambled;

    always_comb begin
        logic [121:0] s;   // s[57:0]: previous bits, s[58 + i]: scrambled bit i
        s = {64'd0, state};
        for (int i = 0; i < 64; i++) begin
            s[58 + i] = in_payload[i] ^ s[19 + i] ^ s[i];
        end
        scrambled = s[121:58];
    end

    always_ff @(posedge clk) begin
        if (en) begin
            out_header  <= in_header;
            out_payload <= scrambled;
            state       <= scrambled[63:6];
        end
        if (rst) begin
            state       <= '1;
            out_header  <= 2'b01;
            out_payload <= 64'h1E;   // a fixed control block until the first scrambled one
        end
    end

endmodule

`default_nettype wire
