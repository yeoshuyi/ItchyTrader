// The Ethernet header of a frame, decoded from a window of its first bytes: destination, source,
// one optional 802.1Q tag, the ethertype, and where the next header starts.
//
// win holds frame byte i in bits [8i +: 8]; nbytes counts the frame bytes in it so far. valid is
// set once the whole header (14 bytes, 18 with a tag) is in the window.
// Parameters : WIN (window bytes, at least 18)
// Latency    : 0 (combinational from the window)
// Back-press.: n/a
// Resources  : a few comparators and 2:1 multiplexers

`default_nettype none

module eth_parse
    import l2_pkt_pkg::*;
#(
    parameter int unsigned WIN = WIN_BYTES
) (
    input  wire  [WIN*8-1:0]  win,
    input  wire  [OFF_W-1:0]  nbytes,
    output logic              valid,
    output eth_hdr_t          hdr
);

    localparam logic [15:0] TPID = 16'h8100;

    function automatic logic [7:0] b(input int unsigned i);
        return win[8*i +: 8];
    endfunction

    wire [15:0] type0 = {b(12), b(13)};
    wire        vlan  = type0 == TPID;

    always_comb begin
        hdr.dst       = {b(0), b(1), b(2), b(3), b(4), b(5)};
        hdr.src       = {b(6), b(7), b(8), b(9), b(10), b(11)};
        hdr.vlan      = vlan;
        hdr.tci       = vlan ? {b(14), b(15)} : 16'd0;
        hdr.ethertype = vlan ? {b(16), b(17)} : type0;
        hdr.l3_off    = vlan ? OFF_W'(18) : OFF_W'(14);
        valid         = nbytes >= OFF_W'(14) && nbytes >= hdr.l3_off;
    end

    wire unused_ok = &{1'b0, win[WIN*8-1:18*8], 1'b0};

endmodule

`default_nettype wire
