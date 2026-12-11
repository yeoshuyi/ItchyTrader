// A UDP or TCP header, decoded from a window of the frame's first bytes at the offset the IPv4
// header gives (l4_off): the ports and checksum, the UDP length or the TCP sequence, ack, header
// length, flags, window and urgent pointer, and where the payload starts.
//
// win holds frame byte i in bits [8i +: 8]; nbytes counts the frame bytes in it so far. valid is
// set once l4_valid says an IPv4 header precedes it that is not a fragment (a later fragment has
// no UDP or TCP header, and a first one may be cut short), proto is 17 or 6, and the whole header
// (8 bytes, or the TCP header length with its options) is in the window. A header that runs past
// the window never becomes valid. Fields of the other protocol read 0.
// Parameters : WIN (window bytes)
// Latency    : 0 (combinational from the window)
// Back-press.: n/a
// Resources  : the field multiplexers over l4_off

`default_nettype none

module l4_parse
    import l2_pkt_pkg::*;
#(
    parameter int unsigned WIN = WIN_BYTES
) (
    input  wire  [WIN*8-1:0]  win,
    input  wire  [OFF_W-1:0]  nbytes,
    input  wire               l4_valid,
    input  wire  [7:0]        proto,
    input  wire  [OFF_W-1:0]  l4_off,
    output logic              valid,
    output l4_hdr_t           hdr
);

    localparam logic [7:0] PROTO_TCP = 8'd6, PROTO_UDP = 8'd17;

    function automatic logic [7:0] b(input logic [OFF_W-1:0] k);
        logic [OFF_W:0] i;
        i = {1'b0, l4_off} + {1'b0, k};
        return i < (OFF_W + 1)'(WIN) ? win[8*i +: 8] : 8'd0;
    endfunction

    logic [OFF_W:0] hdr_end;
    logic [3:0]     data_off;
    logic [7:0]     b12;

    always_comb begin
        hdr          = '0;
        hdr.udp      = proto == PROTO_UDP;
        hdr.tcp      = proto == PROTO_TCP;
        hdr.src_port = {b(0), b(1)};
        hdr.dst_port = {b(2), b(3)};
        b12          = b(12);
        data_off     = b12[7:4];
        if (hdr.udp) begin
            hdr.udp_len = {b(4), b(5)};
            hdr.csum    = {b(6), b(7)};
            hdr_end     = {1'b0, l4_off} + (OFF_W + 1)'(8);
        end else begin
            hdr.seq      = {b(4), b(5), b(6), b(7)};
            hdr.ack      = {b(8), b(9), b(10), b(11)};
            hdr.data_off = data_off;
            hdr.flags    = {b12[0], b(13)};
            hdr.window   = {b(14), b(15)};
            hdr.csum     = {b(16), b(17)};
            hdr.urgent   = {b(18), b(19)};
            hdr_end      = {1'b0, l4_off} + (OFF_W + 1)'({data_off, 2'b00});
        end
        hdr.payload_off = hdr_end[OFF_W-1:0];
        valid = l4_valid && (hdr.udp || (hdr.tcp && data_off >= 4'd5))
             && hdr_end <= (OFF_W + 1)'(WIN) && {1'b0, nbytes} >= hdr_end;
    end

    wire unused_ok = &{1'b0, b12[3:1], 1'b0};  // TCP's reserved bits

endmodule

`default_nettype wire
