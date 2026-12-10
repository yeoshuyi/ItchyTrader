// Classifies one descrambled 10GBASE-R block (IEEE 802.3 clause 49) for the receive MAC.
//
// The MAC works on blocks directly instead of decoding to XGMII first, which saves the decoder's
// register. Only what framing needs is decoded:
//   is_data    : a data block (all 8 lanes are frame bytes)
//   is_start0  : start in lane 0 (type 0x78); the frame's first byte is lane 0 of the next block
//   is_start4  : start in lane 4 (types 0x33 and 0x66); the first byte is lane 4 of the next block
//   is_term    : terminate (types 0x87..0xFF); term_n frame bytes come before it (0..7)
//   is_bad     : an invalid sync header or an unknown block type
// Any other control block (idles, ordered sets) sets none of them.
// bytes is the block's frame bytes with lane i in bits 8i+7:8i: the payload for a data block, and
// the payload shifted down past the type byte for a terminate block (lanes >= term_n undefined).
// Parameters : none
// Latency    : 0 (combinational)
// Back-press.: none
// Resources  : about 20 LUTs plus a 64-bit 2:1 mux

`default_nettype none

module eth_rx_blocktype (
    input  wire  [1:0]  header,
    input  wire  [63:0] payload,
    output logic        is_data,
    output logic        is_start0,
    output logic        is_start4,
    output logic        is_term,
    output logic [2:0]  term_n,
    output logic        is_bad,
    output logic [63:0] bytes
);

    localparam logic [1:0] SYNC_DATA = 2'b10;
    localparam logic [1:0] SYNC_CTRL = 2'b01;

    wire [7:0] block_type = payload[7:0];
    wire       ctrl       = header == SYNC_CTRL;

    always_comb begin
        is_data   = header == SYNC_DATA;
        is_start0 = 1'b0;
        is_start4 = 1'b0;
        is_term   = 1'b0;
        term_n    = '0;
        is_bad    = header != SYNC_DATA && header != SYNC_CTRL;
        if (ctrl) begin
            unique case (block_type)
                8'h78:        is_start0 = 1'b1;
                8'h33, 8'h66: is_start4 = 1'b1;
                8'h87: begin is_term = 1'b1; term_n = 3'd0; end
                8'h99: begin is_term = 1'b1; term_n = 3'd1; end
                8'hAA: begin is_term = 1'b1; term_n = 3'd2; end
                8'hB4: begin is_term = 1'b1; term_n = 3'd3; end
                8'hCC: begin is_term = 1'b1; term_n = 3'd4; end
                8'hD2: begin is_term = 1'b1; term_n = 3'd5; end
                8'hE1: begin is_term = 1'b1; term_n = 3'd6; end
                8'hFF: begin is_term = 1'b1; term_n = 3'd7; end
                8'h1E, 8'h2D, 8'h4B, 8'h55: ;
                default:      is_bad = 1'b1;
            endcase
        end
        bytes = is_data ? payload : {8'h00, payload[63:8]};
    end

endmodule

`default_nettype wire
