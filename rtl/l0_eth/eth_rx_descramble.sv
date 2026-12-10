// SPDX-License-Identifier: MIT
// Copyright (c) 2026 AS02MC04-BSP contributors
// Derived from AS02MC04-BSP lib/rtl/bsp_baser_descrambler.sv, reduced to one block per cycle, with
// an optional output register.
//
// 10GBASE-R self-synchronising descrambler, G(x) = 1 + x^39 + x^58 (IEEE 802.3 49.2.10).
// Recovers one block payload per enabled cycle from the received bits only, so it is in step after
// the first 58 bits. The sync header is not scrambled and passes through beside the payload.
// Parameters : OUT_REG = 1 registers the outputs (the BSP's behaviour); OUT_REG = 0 descrambles
//              combinationally (one XOR3 level) so the next stage registers it, saving a cycle
// Latency    : OUT_REG cycles
// Back-press.: none; en qualifies each input block
// Resources  : 58 flip-flops of state, 64 LUTs (+ 66 flip-flops with OUT_REG = 1)

`default_nettype none

module eth_rx_descramble #(
    parameter bit OUT_REG = 1'b0
) (
    input  wire         clk,
    input  wire         en,
    input  wire  [1:0]  in_header,
    input  wire  [63:0] in_payload,
    output logic [1:0]  out_header,
    output logic [63:0] out_payload
);

    logic [57:0] state = '0;   // the last 58 received bits, state[57] most recent
    logic [63:0] plain;

    always_comb begin
        logic [121:0] s;
        s = {in_payload, state};
        for (int i = 0; i < 64; i++) begin
            plain[i] = s[58 + i] ^ s[19 + i] ^ s[i];
        end
    end

    always_ff @(posedge clk) begin
        if (en) state <= in_payload[63:6];
    end

    if (OUT_REG) begin : g_reg
        always_ff @(posedge clk) begin
            if (en) begin
                out_header  <= in_header;
                out_payload <= plain;
            end
        end
    end else begin : g_comb
        assign out_header  = in_header;
        assign out_payload = plain;
    end

endmodule

`default_nettype wire
