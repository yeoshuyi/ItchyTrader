// Updates an Internet checksum for changed data without summing it again (RFC 1624, eqn. 3):
// HC' = ~(~HC + sum(~m) + sum(m')), over the N 16-bit words that change from old (m) to new (m').
//
// The words are on the checksum's own grid (paired from the checksummed data's first byte). A
// word that doesn't change may be given with old == new. Unlike eqn. 2, this never turns a
// checksum into 0x0000 by mistake; the one difference from summing again is data that is all zero,
// whose checksum both 0x0000 and 0xFFFF stand for.
// Parameters : N (words, at least 1)
// Latency    : 0 (combinational)
// Back-press.: n/a
// Resources  : a (2N + 1)-input 16-bit adder and a fold

`default_nettype none

module csum_incr #(
    parameter int unsigned N = 2
) (
    input  wire  [15:0]         hc,
    input  wire  [N-1:0][15:0]  old_words,
    input  wire  [N-1:0][15:0]  new_words,
    output logic [15:0]         hc_new
);

    localparam int unsigned AW = 16 + $clog2(2 * N + 2);

    logic [AW-1:0] acc;
    logic [16:0]   a;
    logic [15:0]   b;

    // Complements taken at 16 bits: inside a wider cast, ~ would set the upper bits too.
    wire  [15:0]        not_hc  = ~hc;
    wire  [N-1:0][15:0] not_old = ~old_words;

    always_comb begin
        acc = AW'(not_hc);
        for (int unsigned i = 0; i < N; i++) begin
            acc += AW'(not_old[i]) + AW'(new_words[i]);
        end
        // Fold the carries back in. The second fold can't carry: if the first did, its low 16 bits
        // are small.
        a      = 17'(acc[15:0]) + 17'(acc[AW-1:16]);
        b      = a[15:0] + 16'(a[16]);
        hc_new = ~b;
    end

endmodule

`default_nettype wire
