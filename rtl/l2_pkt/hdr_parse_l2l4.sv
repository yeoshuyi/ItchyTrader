// Cut-through parser of a frame's Ethernet, IPv4 and UDP or TCP headers, from the lane-0 aligned
// receive stream.
//
// The frame's first WIN bytes are kept in a register window as their beats arrive, with a count
// of the bytes seen; eth_parse, ipv4_parse and l4_parse decode it, each at the offset the layer
// below gives. Those offsets are registered: each is known at least two beats before the header
// that needs it is complete, so that costs no latency and keeps the decode shallow. The IPv4
// header checksum is summed as the header streams in, four words a beat. Each header's valid rises the cycle after the beat that brings its last byte, with
// its fields, and both stay until the next frame's first beat (so they can be used up to and at
// tlast and after). A header that is absent, cut short by the frame's end, or runs past the window
// never becomes valid: ipv4_valid needs ethertype 0x0800, l4_valid an IPv4 header that is not a
// fragment.
// Parameters : WIN (window bytes, a multiple of 8, at least 18; 80 holds a tagged frame with a
//              20-byte IPv4 header and a TCP header with 20 bytes of options)
// Latency    : 1 cycle from the beat holding a header's last byte to its valid
// Back-press.: none; s_axis_tvalid may have gaps
// Resources  : WIN x 8 + 46 flip-flops, eth_parse, ipv4_parse, l4_parse

`default_nettype none

module hdr_parse_l2l4
    import l2_pkt_pkg::*;
#(
    parameter int unsigned WIN = WIN_BYTES
) (
    input  wire         clk,
    input  wire         rst,

    input  wire  [63:0] s_axis_tdata,
    input  wire  [7:0]  s_axis_tkeep,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tlast,

    output logic        eth_valid,
    output eth_hdr_t    eth,
    output logic        ipv4_valid,
    output ipv4_hdr_t   ipv4,
    output logic        l4_valid,
    output l4_hdr_t     l4
);

    localparam int unsigned BEATS = WIN / 8;

    if (WIN % 8 != 0 || WIN < 18 || WIN > 255) begin : g_bad
        $error("hdr_parse_l2l4: WIN must be a multiple of 8 in 18..255");
    end

    logic [WIN*8-1:0] win;
    logic [OFF_W-1:0] nbytes;
    logic             in_frame;

    wire [3:0]       count = 4'($countones(s_axis_tkeep));
    wire [OFF_W-1:0] base  = in_frame ? nbytes : '0;   // bytes before this beat
    wire [OFF_W:0]   total = {1'b0, base} + (OFF_W + 1)'(count);

    always_ff @(posedge clk) begin
        if (s_axis_tvalid) begin
            for (int unsigned k = 0; k < BEATS; k++) begin
                if (base[OFF_W-1:3] == (OFF_W - 3)'(k)) win[64*k +: 64] <= s_axis_tdata;
            end
            nbytes   <= total[OFF_W] ? '1 : total[OFF_W-1:0];
            in_frame <= !s_axis_tlast;
        end
        if (rst) begin
            nbytes   <= '0;
            in_frame <= 1'b0;
        end
    end

    // ------------------------------------------------------------------ IPv4 header checksum
    // The plain sum of the header's 16-bit words, folded only in ipv4_parse: 30 words fit 21 bits.
    // A header starts at an even byte, so no word straddles two beats. In beat 1 the only header
    // word can be bytes 14-15, without a VLAN tag (bytes 12-13 are in that beat). Later beats take
    // the start from the window, and the end once the IHL byte is there; until then the header runs
    // past the beat anyway (it is at least 20 bytes).
    logic [20:0]      ip_sum;
    logic [OFF_W-1:0] l3_off_q, l4_off_q;

    wire              beat1  = base == OFF_W'(8);
    wire              vlan1  = {s_axis_tdata[39:32], s_axis_tdata[47:40]} == 16'h8100;
    wire [3:0]        ihl_b  = eth.l3_off == OFF_W'(18) ? win[8*18 +: 4] : win[8*14 +: 4];
    wire [OFF_W+1:0]  ip_end = base > eth.l3_off
                             ? (OFF_W + 2)'(eth.l3_off) + (OFF_W + 2)'({ihl_b, 2'b00}) : '1;
    logic [3:0]       take;
    logic [17:0]      beat_sum;

    always_comb begin
        for (int unsigned w = 0; w < 4; w++) begin
            if (beat1) begin
                take[w] = w == 3 && !vlan1;
            end else begin
                take[w] = (OFF_W + 2)'(base) + (OFF_W + 2)'(2 * w) >= (OFF_W + 2)'(eth.l3_off)
                       && (OFF_W + 2)'(base) + (OFF_W + 2)'(2 * w) < ip_end;
            end
            take[w] = take[w] && s_axis_tkeep[2*w+1];
        end
        beat_sum = '0;
        for (int unsigned w = 0; w < 4; w++) begin
            if (take[w]) beat_sum += 18'({s_axis_tdata[16*w +: 8], s_axis_tdata[16*w+8 +: 8]});
        end
    end

    always_ff @(posedge clk) begin
        if (s_axis_tvalid) ip_sum <= (in_frame ? ip_sum : 21'd0) + 21'(beat_sum);
        l3_off_q <= eth.l3_off;
        l4_off_q <= ipv4.l4_off;
        if (rst) ip_sum <= '0;
    end

    // ------------------------------------------------------------------ the headers
    eth_parse #(.WIN(WIN)) eth_i (.win(win), .nbytes(nbytes), .valid(eth_valid), .hdr(eth));

    ipv4_parse #(.WIN(WIN)) ipv4_i (
        .win(win), .nbytes(nbytes), .l3_valid(eth_valid && eth.ethertype == 16'h0800),
        .l3_off(l3_off_q), .hdr_sum(ip_sum), .valid(ipv4_valid), .hdr(ipv4)
    );

    l4_parse #(.WIN(WIN)) l4_i (
        .win(win), .nbytes(nbytes), .l4_valid(ipv4_valid && !ipv4.fragment), .proto(ipv4.proto),
        .l4_off(l4_off_q), .valid(l4_valid), .hdr(l4)
    );

endmodule

`default_nettype wire
