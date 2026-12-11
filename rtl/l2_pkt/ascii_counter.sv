// A counter kept as N ASCII digits (decimal, or upper-case hex), with its contribution to an
// Internet checksum: for the Order Token, which is ASCII and must never repeat.
//
// ascii holds the digits, the most significant first (byte 0 in bits [8N-1 -: 8], as it goes on
// the wire). inc steps the counter by one; load sets it from load_ascii (the host's starting value,
// for example a session prefix and a count). ascii changes the next cycle; two cycles after that,
// with ready:
//   sum      the folded ones'-complement sum of the digits as 16-bit words on the checksum grid,
//            the first digit at an even grid position unless ODD: what the FPGA adds to a
//            template's partial checksum, which leaves the token out;
//   delta    sum(new) + ~sum(old), the change from the previous value: a checksum over the old
//            digits becomes ~(~HC + delta) (RFC 1624);
//   wrapped  sticky: the counter stepped from all digits at their highest back to zero, so a token
//            would repeat. Cleared by load.
//   load_bad load_ascii held a character that is not a digit of BASE; the digits were set to zero.
//            Cleared by a good load.
// The next value and the sums are worked out over the cycles after a change, so inc and load come
// only with ready, at most every third cycle (an Order Token steps once per order).
// Parameters : DIGITS (1..32), BASE (10 or 16), ODD (the first digit's grid position is odd)
// Latency    : ascii 1 cycle from inc or load; sum, delta and ready 3
// Back-press.: n/a
// Resources  : DIGITS x 20 + 56 flip-flops, a carry chain, a DIGITS-byte adder

`default_nettype none

module ascii_counter #(
    parameter int unsigned DIGITS = 14,
    parameter int unsigned BASE   = 10,
    parameter bit          ODD    = 1'b0
) (
    input  wire                     clk,
    input  wire                     rst,
    input  wire                     inc,
    input  wire                     load,
    input  wire  [8*DIGITS-1:0]     load_ascii,
    output logic [8*DIGITS-1:0]     ascii,
    output logic [15:0]             sum,
    output logic [15:0]             delta,
    output logic                    wrapped,
    output logic                    load_bad,
    output logic                    ready
);

    if (DIGITS < 1 || DIGITS > 32 || (BASE != 10 && BASE != 16)) begin : g_bad
        $error("ascii_counter: DIGITS must be 1..32 and BASE 10 or 16");
    end

    localparam logic [3:0] TOP = 4'(BASE - 1);

    function automatic logic [7:0] to_ascii(input logic [3:0] d);
        return d < 4'd10 ? 8'h30 + 8'(d) : 8'h41 + 8'(d) - 8'd10;
    endfunction

    function automatic logic is_digit(input logic [7:0] c);
        return (c >= 8'h30 && c <= 8'h39) || (BASE == 16 && c >= 8'h41 && c <= 8'h46);
    endfunction

    function automatic logic [3:0] from_ascii(input logic [7:0] c);
        return c <= 8'h39 ? 4'(c - 8'h30) : 4'(c - 8'h41 + 8'd10);
    endfunction

    // The ones'-complement sum of digit bytes on the checksum grid, folded.
    function automatic logic [15:0] grid_sum(input logic [8*DIGITS-1:0] bytes);
        logic [23:0] acc;
        logic [16:0] f;
        acc = '0;
        for (int unsigned i = 0; i < DIGITS; i++) begin
            logic [7:0] b;
            b = bytes[8*(DIGITS-1-i) +: 8];
            if (((i + (ODD ? 1 : 0)) % 2) == 0) acc += {8'd0, b, 8'd0};  // the word's high byte
            else                                acc += {16'd0, b};
        end
        f = 17'(acc[15:0]) + 17'(acc[23:16]);
        return f[15:0] + 16'(f[16]);
    endfunction

    localparam logic [8*DIGITS-1:0] ZEROS = {DIGITS{8'h30}};

    // Digit i (0 is the most significant) of the current value; the next value, precomputed.
    logic [DIGITS-1:0][3:0] d, d_next, d_load, nxt_d;
    logic [8*DIGITS-1:0]    next_ascii, nxt_ascii;
    logic                   wrap_now, nxt_wrap, good;
    logic [15:0]            sum_a;     // the new value's sum, a cycle before sum
    logic [1:0]             settle;    // cycles until the precomputed values are current

    always_comb begin
        logic c;  // the carry into the digit at hand, least significant first
        c    = 1'b1;
        good = 1'b1;
        for (int unsigned k = 0; k < DIGITS; k++) begin
            int unsigned i;
            i         = DIGITS - 1 - k;
            d_next[i] = c ? (d[i] == TOP ? 4'd0 : d[i] + 4'd1) : d[i];
            c         = c && d[i] == TOP;
        end
        wrap_now = c;
        for (int unsigned i = 0; i < DIGITS; i++) begin
            next_ascii[8*(DIGITS-1-i) +: 8] = to_ascii(d_next[i]);
            d_load[i] = from_ascii(load_ascii[8*(DIGITS-1-i) +: 8]);
            good      = good && is_digit(load_ascii[8*(DIGITS-1-i) +: 8]);
        end
    end

    wire [15:0] not_sum = ~sum;  // at 16 bits: inside a wider cast, ~ would set the upper bits
    wire [16:0] diff    = 17'(sum_a) + 17'(not_sum);

    assign ready = settle == 2'd0;

    always_ff @(posedge clk) begin
        // Stage 1, the cycle after a change: the new value's sum, and the value after it.
        sum_a     <= grid_sum(ascii);
        nxt_d     <= d_next;
        nxt_ascii <= next_ascii;
        nxt_wrap  <= wrap_now;
        if (settle != 2'd0) settle <= settle - 2'd1;
        // Stage 2: the sum and the change.
        if (settle == 2'd1) begin
            sum   <= sum_a;
            delta <= diff[15:0] + 16'(diff[16]);
        end
        if (load) begin
            d        <= good ? d_load : '0;
            ascii    <= good ? load_ascii : ZEROS;
            wrapped  <= 1'b0;
            load_bad <= !good;
            settle   <= 2'd2;
        end else if (inc) begin
            d      <= nxt_d;
            ascii  <= nxt_ascii;
            settle <= 2'd2;
            if (nxt_wrap) wrapped <= 1'b1;
        end
        if (rst) begin
            d        <= '0;
            ascii    <= ZEROS;
            sum      <= grid_sum(ZEROS);
            delta    <= '0;
            wrapped  <= 1'b0;
            load_bad <= 1'b0;
            settle   <= 2'd2;
        end
    end

endmodule

`default_nettype wire
