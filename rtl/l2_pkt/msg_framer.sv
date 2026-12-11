// Finds the length-prefixed records in a frame's payload as the beats stream, and marks every lane
// of the current beat with the record it belongs to, in the same cycle.
//
// The payload (pay_off, pay_len: from the header parser, e.g. the UDP payload) holds a header of
// HDR_SKIP bytes, then records: a LEN_W-byte big-endian length, then that many message bytes
// (MoldUDP64: 20 and 2). From registered state and the current beat, the framer decodes up to two
// lengths that complete in the beat (a length may begin in the previous beat) and gives, for each
// lane:
//   lane_msg   the lane holds a message byte (not a length, the payload header or what follows);
//   lane_off   its offset in that message (0 is the first byte, e.g. an ITCH message type);
//   lane_idx   the record's index in the payload, from 0.
// rec_valid[k] announces a record whose length completed in this beat (k = 0 first), with the
// frame offset of its first message byte, its length and index. A record that runs past the
// payload, or a third length completing in one beat (two messages of 3 bytes or less between
// them), sets error for the rest of the frame and stops the framing; the lanes before it stay
// marked. error is meaningful with each beat of a frame.
//
// The state is kept relative to the next beat: how far ahead the next length starts (negative if
// it began in the beat before), the payload's end and the current message's end, which each beat
// moves back by its byte count; and the payload bytes left after the next length, which only a
// record changes. A second length can only land in a beat after a message shorter than 16 bytes,
// so the decode in a beat is small-number arithmetic and a compare or two.
// pay_valid rises a cycle after the beat that completes the header before the payload, as
// hdr_parse_l2l4's l4_valid does, and may stay high from the previous frame through the next
// frame's first beat. It is registered here, so the first length must come at least two beats
// later: HDR_SKIP >= 16.
// Parameters : HDR_SKIP (payload header bytes, at least 16), LEN_W (length bytes, 1..4)
// Latency    : 0: the lane marks and records are for the beat on the bus (from registered state)
// Back-press.: none; s_axis_tvalid may have gaps
// Resources  : about 170 flip-flops, two length decoders, eight lane classifiers

`default_nettype none

module msg_framer #(
    parameter int unsigned HDR_SKIP = 20,
    parameter int unsigned LEN_W    = 2,
    localparam int unsigned FW      = 16   // frame byte offsets and lengths
) (
    input  wire              clk,
    input  wire              rst,

    input  wire  [63:0]      s_axis_tdata,
    input  wire  [7:0]       s_axis_tkeep,
    input  wire              s_axis_tvalid,
    input  wire              s_axis_tlast,

    input  wire              pay_valid,
    input  wire  [FW-1:0]    pay_off,
    input  wire  [FW-1:0]    pay_len,

    output logic [7:0]       lane_msg,
    output logic [7:0][FW-1:0] lane_off,
    output logic [7:0][7:0]  lane_idx,
    output logic [1:0]       rec_valid,
    output logic [1:0][FW-1:0] rec_start,
    output logic [1:0][FW-1:0] rec_len,
    output logic [1:0][7:0]  rec_idx,
    output logic             error
);

    if (HDR_SKIP < 16 || LEN_W < 1 || LEN_W > 4) begin : g_bad
        $error("msg_framer: HDR_SKIP must be at least 16 and LEN_W 1..4");
    end

    localparam int unsigned RW = FW + 2;  // signed distances from a beat's first byte
    typedef logic signed [RW-1:0] dist_t;

    // ------------------------------------------------------------------ registered state
    logic            in_frame;   // a beat of this frame has been seen
    logic [FW-1:0]   nbytes;     // bytes of this frame before the next beat
    logic [63:0]     prev;       // the previous beat (a length may begin there)
    logic            active;     // framing this frame's payload
    logic            bad;        // stopped by an error
    dist_t           len_at;     // where the next length starts
    dist_t           pay_end;    // where the payload ends
    dist_t           room;       // payload bytes after the next length (pay_end - len_at - LEN_W)
    logic [7:0]      idx_q;      // index of the next record
    logic            cur_q;      // a message is streaming
    dist_t           cur_left;   // where it ends
    logic [FW-1:0]   cur_off;    // its offset at the next beat's first byte
    logic [7:0]      cur_idx;

    // ------------------------------------------------------------------ this beat
    // State belongs to this frame only once its first beat has gone by.
    wire          act  = active && in_frame && s_axis_tvalid;
    wire          cur  = cur_q && in_frame;
    wire [FW-1:0] base = in_frame ? nbytes : '0;
    wire [3:0]    n    = 4'($countones(s_axis_tkeep));
    dist_t        nd;
    assign nd = dist_t'(n);

    typedef logic signed [6:0] near_t;   // a distance inside this beat or just past it
    wire          end_near = pay_end < 16;
    wire near_t   end_s    = near_t'(pay_end);

    // Byte at distance d from this beat's first byte (-8..7: this beat or the one before).
    function automatic logic [7:0] byte_at(input near_t d);
        logic [2:0] k;
        k = d[2:0];
        return d < 0 ? prev[8*k +: 8] : s_axis_tdata[8*k +: 8];
    endfunction

    function automatic logic [FW-1:0] length_at(input near_t d);
        logic [31:0] v;
        v = '0;
        for (int unsigned i = 0; i < LEN_W; i++) v = {v[23:0], byte_at(d + near_t'(i))};
        return v[31:FW] != '0 ? '1 : v[FW-1:0];  // too long for any frame: runs past the payload
    endfunction

    // A length starting at distance d completes in this beat and inside the payload.
    function automatic logic lands(input near_t d);
        return d + near_t'(LEN_W) <= near_t'(n) && (!end_near || d + near_t'(LEN_W) <= end_s);
    endfunction

    logic          a_ok, b_ok, a_over, b_over, dense, a_big, b_big;
    logic [FW-1:0] a_len, b_len;
    near_t         la, a_start, a_end, b_start, b_end;
    dist_t         room_b;

    always_comb begin
        la      = near_t'(len_at);
        a_ok    = act && len_at < 8 && lands(la);
        a_len   = length_at(la);
        a_start = la + near_t'(LEN_W);
        a_big   = a_len[FW-1:4] != '0;  // ends past this beat
        a_end   = a_start + near_t'(a_len[3:0]);
        a_over  = a_ok && dist_t'({2'b00, a_len}) > room;

        room_b  = room - dist_t'(LEN_W) - dist_t'(a_len[3:0]);
        b_ok    = a_ok && !a_over && !a_big && lands(a_end);
        b_len   = length_at(a_end);
        b_start = a_end + near_t'(LEN_W);
        b_big   = b_len[FW-1:4] != '0;
        b_end   = b_start + near_t'(b_len[3:0]);
        b_over  = b_ok && dist_t'({2'b00, b_len}) > room_b;
        dense   = b_ok && !b_over && !b_big && lands(b_end);

        error     = (bad && in_frame) || a_over || b_over || dense;
        rec_valid = {b_ok && !b_over, a_ok && !a_over};
        rec_start = {base + FW'(b_start), base + FW'(a_start)};
        rec_len   = {b_len, a_len};
        rec_idx   = {idx_q + 8'd1, idx_q};

        for (int unsigned j = 0; j < 8; j++) begin
            lane_msg[j] = 1'b0;
            lane_off[j] = '0;
            lane_idx[j] = '0;
            if (s_axis_tvalid && s_axis_tkeep[j]) begin
                if (cur && dist_t'(j) < cur_left) begin
                    lane_msg[j] = 1'b1;
                    lane_off[j] = cur_off + FW'(j);
                    lane_idx[j] = cur_idx;
                end else if (rec_valid[0] && near_t'(j) >= a_start && (a_big || near_t'(j) < a_end)) begin
                    lane_msg[j] = 1'b1;
                    lane_off[j] = FW'(near_t'(j) - a_start);
                    lane_idx[j] = idx_q;
                end else if (rec_valid[1] && near_t'(j) >= b_start && (b_big || near_t'(j) < b_end)) begin
                    lane_msg[j] = 1'b1;
                    lane_off[j] = FW'(near_t'(j) - b_start);
                    lane_idx[j] = idx_q + 8'd1;
                end
            end
        end
    end

    // ------------------------------------------------------------------ next state
    // Where the next beat starts, and the payload's start when it is first seen.
    wire [FW-1:0] next_base = s_axis_tvalid ? base + FW'(n) : base;
    wire          start     = in_frame && !active && !bad && pay_valid;
    wire dist_t   a_next    = dist_t'(la) + dist_t'(LEN_W) + dist_t'({2'b00, a_len});  // a's end
    wire dist_t   b_next    = a_next + dist_t'(LEN_W) + dist_t'({2'b00, b_len});

    always_ff @(posedge clk) begin
        if (s_axis_tvalid) begin
            prev     <= s_axis_tdata;
            nbytes   <= next_base;
            in_frame <= !s_axis_tlast;
            len_at   <= len_at - nd;
            pay_end  <= pay_end - nd;
            cur_left <= cur_left - nd;
            cur_off  <= cur_off + FW'(n);
        end
        if (a_over || b_over || dense) begin
            active <= 1'b0;
            bad    <= 1'b1;
            cur_q  <= 1'b0;
        end else if (rec_valid[1]) begin
            cur_q    <= 1'b1;
            cur_left <= b_next - nd;
            cur_off  <= FW'(nd - dist_t'(b_start));
            cur_idx  <= idx_q + 8'd1;
            idx_q    <= idx_q + 8'd2;
            len_at   <= b_next - nd;
            room     <= room_b - dist_t'(LEN_W) - dist_t'({2'b00, b_len});
        end else if (rec_valid[0]) begin
            cur_q    <= 1'b1;
            cur_left <= a_next - nd;
            cur_off  <= FW'(nd - dist_t'(a_start));
            cur_idx  <= idx_q;
            idx_q    <= idx_q + 8'd1;
            len_at   <= a_next - nd;
            room     <= room - dist_t'(LEN_W) - dist_t'({2'b00, a_len});
        end
        if (start) begin
            active  <= 1'b1;
            len_at  <= dist_t'({2'b00, pay_off}) + dist_t'(HDR_SKIP) - dist_t'({2'b00, next_base});
            pay_end <= dist_t'({2'b00, pay_off}) + dist_t'({2'b00, pay_len})
                     - dist_t'({2'b00, next_base});
            room    <= dist_t'({2'b00, pay_len}) - dist_t'(HDR_SKIP + LEN_W);
        end
        if (s_axis_tvalid && !in_frame) begin  // a new frame
            active <= 1'b0;
            bad    <= 1'b0;
            cur_q  <= 1'b0;
            idx_q  <= '0;
        end
        if (rst) begin
            in_frame <= 1'b0;
            nbytes   <= '0;
            active   <= 1'b0;
            bad      <= 1'b0;
            cur_q    <= 1'b0;
            idx_q    <= '0;
        end
    end

endmodule

`default_nettype wire
