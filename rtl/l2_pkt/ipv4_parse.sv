// An IPv4 header, decoded from a window of the frame's first bytes at the offset the Ethernet
// header gives (l3_off): every field, whether the header checksum is right, whether the packet is
// a fragment, and where the next header starts. The checksum is checked on hdr_sum, the plain sum
// of all ihl header words (options included), which hdr_parse_l2l4 adds up as the header streams
// in: adding 30 words here would be far too slow. It is folded into one's complement here.
//
// win holds frame byte i in bits [8i +: 8]; nbytes counts the frame bytes in it so far. valid is
// set once l3_valid says the frame carries IPv4 (ethertype 0x0800), the version is 4 with a
// header of at least 5 words, and the whole header, options included, is in the window. A header
// that runs past the window never becomes valid.
// Parameters : WIN (window bytes)
// Latency    : 0 (combinational from the window)
// Back-press.: n/a
// Resources  : the field multiplexers over l3_off
//
// Each field's bytes are picked at a run-time offset, so the window bits in front of l3_off are
// not all used; that is expected.

`default_nettype none

module ipv4_parse
    import l2_pkt_pkg::*;
#(
    parameter int unsigned WIN = WIN_BYTES
) (
    input  wire  [WIN*8-1:0]  win,
    input  wire  [OFF_W-1:0]  nbytes,
    input  wire               l3_valid,
    input  wire  [OFF_W-1:0]  l3_off,
    input  wire  [20:0]       hdr_sum,
    output logic              valid,
    output ipv4_hdr_t         hdr
);

    function automatic logic [7:0] b(input logic [OFF_W-1:0] k);
        logic [OFF_W:0] i;
        i = {1'b0, l3_off} + {1'b0, k};
        return i < (OFF_W + 1)'(WIN) ? win[8*i +: 8] : 8'd0;
    endfunction

    logic [3:0]  version;
    logic [7:0]  b0, b6;
    logic [16:0] fold;
    logic [OFF_W:0] hdr_end;

    always_comb begin
        b0            = b(0);
        b6            = b(6);
        version       = b0[7:4];
        hdr.ihl       = b0[3:0];
        hdr.tos       = b(1);
        hdr.total_len = {b(2), b(3)};
        hdr.id        = {b(4), b(5)};
        hdr.df        = b6[6];
        hdr.mf        = b6[5];
        hdr.frag_off  = {b6[4:0], b(7)};
        hdr.ttl       = b(8);
        hdr.proto     = b(9);
        hdr.csum      = {b(10), b(11)};
        hdr.src       = {b(12), b(13), b(14), b(15)};
        hdr.dst       = {b(16), b(17), b(18), b(19)};
        hdr.fragment  = hdr.mf || hdr.frag_off != '0;

        fold          = 17'(hdr_sum[15:0]) + 17'(hdr_sum[20:16]);
        // Right when the folded sum is 0xFFFF. Folding at most 31 carries into 16 bits can't wrap
        // twice, so a carry out of the fold means it isn't, and no end-around add is needed.
        hdr.csum_ok   = fold == 17'h0FFFF;

        hdr_end    = {1'b0, l3_off} + (OFF_W + 1)'({hdr.ihl, 2'b00});
        hdr.l4_off = hdr_end[OFF_W-1:0];
        valid      = l3_valid && version == 4'd4 && hdr.ihl >= 4'd5
                  && hdr_end <= (OFF_W + 1)'(WIN) && {1'b0, nbytes} >= hdr_end;
    end

    wire unused_ok = &{1'b0, b6[7], 1'b0};  // the reserved flag bit

endmodule

`default_nettype wire
