// Overwrites fields of a frame as it passes and fixes the Internet checksums that cover them, so
// the frame leaves with the new values and still checks.
//
// Up to 4 fields (FIELD_OFF[i]: frame byte, past the first beat; FIELD_W[i]: 1..16 bytes) and 2 checksums (CS_OFF[m]:
// the 16-bit checksum field's frame byte, even, at least 16; CS_START[m]: where its range starts,
// which sets each field's word alignment; CS_COVERS[m]: the fields it covers). The values come
// with the frame: new_value[i] to write and old_value[i], what the frame holds there (zeros for a
// template built with a partial checksum), both right-aligned and taken with the frame's first
// beat together with stamp_en[i] (stamp this field in this frame). A checksum becomes
// ~(~HC + sum(new words) + sum(~old words)) over its stamped fields (RFC 1624), the sums worked
// out at the first beat: so a checksum may come before the fields it covers, as the TCP checksum
// comes before an OUCH token. The checksum's own pseudo-header and the rest of the frame are not
// touched.
// The stream passes through: tvalid, tready, tkeep and tlast unchanged; only data bytes of stamped
// fields and their checksums change, in the same cycle.
// Parameters : N (fields, 1..4), M (checksums, 0..2), FIELD_OFF, FIELD_W, CS_OFF, CS_START,
//              CS_COVERS (packed, room for 4 fields and 2 checksums)
// Latency    : 0
// Back-press.: s_axis_tready = m_axis_tready
// Resources  : 2 x 4 x 128 + 40 flip-flops, per-lane byte multiplexers, a 16-bit add per checksum

`default_nettype none

module field_stamp #(
    parameter int unsigned            N         = 1,
    parameter int unsigned            M         = 1,
    parameter logic [3:0][15:0]       FIELD_OFF = '{default: 16'd8},
    parameter logic [3:0][4:0]        FIELD_W   = '{default: 5'd1},
    parameter logic [1:0][15:0]       CS_OFF    = '{default: 16'd16},
    parameter logic [1:0][15:0]       CS_START  = '{default: 16'd0},
    parameter logic [1:0][3:0]        CS_COVERS = '{default: 4'd0}
) (
    input  wire                 clk,
    input  wire                 rst,

    input  wire  [63:0]         s_axis_tdata,
    input  wire  [7:0]          s_axis_tkeep,
    input  wire                 s_axis_tvalid,
    output logic                s_axis_tready,
    input  wire                 s_axis_tlast,

    output logic [63:0]         m_axis_tdata,
    output logic [7:0]          m_axis_tkeep,
    output logic                m_axis_tvalid,
    input  wire                 m_axis_tready,
    output logic                m_axis_tlast,

    input  wire  [N-1:0]        stamp_en,
    input  wire  [N-1:0][127:0] new_value,
    input  wire  [N-1:0][127:0] old_value
);

    if (N < 1 || N > 4 || M > 2) begin : g_bad_count
        $error("field_stamp: N must be 1..4 and M 0..2");
    end
    for (genvar m = 0; m < M; m++) begin : g_check_cs
        if (CS_OFF[m] % 2 != 0 || CS_OFF[m] < 16) begin : g_bad
            $error("field_stamp: a checksum field must be at an even offset of at least 16");
        end
    end
    for (genvar i = 0; i < N; i++) begin : g_check_field
        if (FIELD_W[i] < 1 || FIELD_W[i] > 16 || FIELD_OFF[i] < 8) begin : g_bad
            $error("field_stamp: fields are 1..16 bytes, after the first beat (offset 8 on)");
        end
    end

    wire take = s_axis_tvalid && s_axis_tready;

    // ------------------------------------------------------------------ per frame
    logic              in_frame;
    logic [12:0]       beat;     // index of the beat on the bus (frames up to 64 KB)
    logic [N-1:0]      en_q;
    logic [N-1:0][127:0] new_q, old_q;
    logic [1:0][15:0]  delta;    // per checksum: sum(new) + sum(~old), folded
    logic              summed;   // delta is for this frame

    wire  first = !in_frame;

    // A field's bytes as the 16-bit words it touches on a checksum's grid (odd: it starts at an
    // odd grid position), the rest of a partly covered word zero; summed as they are, or each
    // word complemented. RFC 1624 takes a changed word out as its 16-bit complement: for a word the
    // field only partly covers, complementing byte by byte would leave out the 0xFF of the rest.
    function automatic logic [21:0] word_sum(input logic [127:0] v, input int unsigned w,
                                             input bit odd, input bit complement);
        logic [21:0] acc;
        acc = '0;
        for (int unsigned q = 0; q < 9; q++) begin
            int          hi, lo;   // the field bytes in the word's high and low halves
            logic [15:0] word, not_word;
            hi = 2 * int'(q) - (odd ? 1 : 0);
            lo = hi + 1;
            if (hi < int'(w) && lo >= 0) begin
                word = '0;
                if (hi >= 0)      word[15:8] = v[8*(int'(w)-1-hi) +: 8];
                if (lo < int'(w)) word[7:0]  = v[8*(int'(w)-1-lo) +: 8];
                not_word = ~word;  // at 16 bits
                acc += 22'(complement ? not_word : word);
            end
        end
        return acc;
    endfunction

    function automatic logic [15:0] fold(input logic [24:0] v);
        logic [16:0] a;
        a = 17'(v[15:0]) + 17'(v[24:16]);
        return a[15:0] + 16'(a[16]);
    endfunction

    always_ff @(posedge clk) begin
        if (take) begin
            in_frame <= !s_axis_tlast;
            beat     <= s_axis_tlast ? '0 : beat + 13'd1;
            if (first) begin
                en_q   <= stamp_en;
                new_q  <= new_value;
                old_q  <= old_value;
                summed <= 1'b0;
            end
        end
        // The cycle after the first beat: each checksum's change, from the latched values.
        if (in_frame && !summed) begin
            for (int unsigned m = 0; m < M; m++) begin
                logic [24:0] acc;  // up to 8 fields' worth of 9 words, each under 2^16
                acc = '0;
                for (int unsigned i = 0; i < N; i++) begin
                    if (en_q[i] && CS_COVERS[m][i]) begin
                        bit odd;
                        odd = ((FIELD_OFF[i] - CS_START[m]) % 2) != 0;
                        acc += 25'(word_sum(new_q[i], FIELD_W[i], odd, 1'b0));
                        acc += 25'(word_sum(old_q[i], FIELD_W[i], odd, 1'b1));
                    end
                end
                delta[m] <= fold(acc);
            end
            summed <= 1'b1;
        end
        if (rst) begin
            in_frame <= 1'b0;
            beat     <= '0;
            summed   <= 1'b0;
        end
    end

    // ------------------------------------------------------------------ the beat on the bus
    wire [15:0] base = {beat, 3'b000};

    // The fixed checksums, from the checksum word on the bus (valid when it is there).
    logic [1:0][15:0] fixed;
    always_comb begin
        for (int unsigned m = 0; m < 2; m++) begin
            logic [2:0]  l;
            logic [15:0] hc, not_hc;
            logic [16:0] s;
            l        = CS_OFF[m][2:0];
            hc       = {s_axis_tdata[8*l +: 8], s_axis_tdata[8*(l+1) +: 8]};
            not_hc   = ~hc;
            s        = 17'(not_hc) + 17'(delta[m]);
            fixed[m] = ~(s[15:0] + 16'(s[16]));
        end
    end

    always_comb begin
        logic [15:0] o;
        logic [3:0]  k;
        s_axis_tready = m_axis_tready;
        m_axis_tvalid = s_axis_tvalid;
        m_axis_tkeep  = s_axis_tkeep;
        m_axis_tlast  = s_axis_tlast;
        m_axis_tdata  = s_axis_tdata;
        o = '0;
        k = '0;
        for (int unsigned j = 0; j < 8; j++) begin
            o = base + 16'(j);
            for (int unsigned i = 0; i < N; i++) begin
                k = 4'(o - FIELD_OFF[i]);
                if (!first && en_q[i] && o >= FIELD_OFF[i] && o < FIELD_OFF[i] + 16'(FIELD_W[i])) begin
                    m_axis_tdata[8*j +: 8] = new_q[i][8*(FIELD_W[i]-1-k) +: 8];
                end
            end
        end
        // A checksum field is a whole word of one beat: its offset is even.
        for (int unsigned m = 0; m < M; m++) begin
            if (!first && base == {CS_OFF[m][15:3], 3'b000}) begin
                m_axis_tdata[8*CS_OFF[m][2:0] +: 8]       = fixed[m][15:8];
                m_axis_tdata[8*(CS_OFF[m][2:0] + 1) +: 8] = fixed[m][7:0];
            end
        end
    end

endmodule

`default_nettype wire
