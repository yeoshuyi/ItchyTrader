// The Internet checksum (RFC 1071) of a byte range of a frame, summed as the frame streams.
//
// arm gives the range: start (its first byte's frame offset, any alignment), len (bytes, at least
// 1) and init (a ones'-complement value to add, e.g. the UDP/TCP pseudo-header sum). It applies
// to the frame in progress, or to the next one if given between frames or with a frame's last
// beat; it must come before the beat that holds the range's first byte, and the range must lie
// within the frame. Bytes outside the range count as zero. The words are
// summed on the frame's even-offset grid; for an odd start, the result is byte-swapped, which
// gives the sum paired from the range's first byte (RFC 1071, byte order independence). done
// pulses the cycle after the beat holding the range's last byte, with sum (the folded
// ones'-complement sum, init included) and csum (~sum, the value a checksum field carries).
// Parameters : none
// Latency    : 1 cycle from the beat holding the range's last byte to done
// Back-press.: none; s_axis_tvalid may have gaps
// Resources  : about 100 flip-flops, a 4-word adder, two folds

`default_nettype none

module csum16 (
    input  wire         clk,
    input  wire         rst,

    input  wire  [63:0] s_axis_tdata,
    input  wire  [7:0]  s_axis_tkeep,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tlast,

    input  wire         arm,
    input  wire  [15:0] start,
    input  wire  [15:0] len,
    input  wire  [15:0] init,

    output logic        done,
    output logic [15:0] sum,
    output logic [15:0] csum
);

    typedef logic signed [17:0] dist_t;

    logic        in_frame, armed, odd;
    logic [15:0] nbytes, init_q;
    dist_t       from, to;   // the range, relative to the next beat's first byte
    logic [31:0] acc;

    wire [15:0] base = in_frame ? nbytes : 16'd0;
    wire [3:0]  n    = 4'($countones(s_axis_tkeep));

    logic [7:0]  take;
    logic [18:0] beat_sum;
    always_comb begin
        for (int unsigned j = 0; j < 8; j++) begin
            take[j] = s_axis_tkeep[j] && dist_t'(j) >= from && dist_t'(j) < to;
        end
        beat_sum = '0;
        for (int unsigned w = 0; w < 4; w++) begin
            beat_sum += 19'({take[2*w] ? s_axis_tdata[16*w +: 8] : 8'd0,
                             take[2*w+1] ? s_axis_tdata[16*w+8 +: 8] : 8'd0});
        end
    end
    wire last = armed && s_axis_tvalid && to <= dist_t'(n);

    // Where the next beat starts: after this frame's last beat, or between frames, a new frame.
    wire [15:0] next_base = !s_axis_tvalid ? base : s_axis_tlast ? 16'd0 : base + 16'(n);

    // Folding: the sum of up to 4800 words fits 32 bits; two folds bring it to 16.
    function automatic logic [15:0] fold(input logic [31:0] v);
        logic [16:0] a;
        a = 17'(v[15:0]) + 17'(v[31:16]);
        return a[15:0] + 16'(a[16]);
    endfunction

    logic [31:0] acc_now;
    logic [15:0] folded, swapped;
    logic [16:0] with_init;
    always_comb begin
        acc_now   = acc + 32'(beat_sum);
        folded    = fold(acc_now);
        swapped   = odd ? {folded[7:0], folded[15:8]} : folded;
        with_init = 17'(swapped) + 17'(init_q);
    end

    always_ff @(posedge clk) begin
        done <= 1'b0;
        if (s_axis_tvalid) begin
            nbytes   <= base + 16'(n);
            in_frame <= !s_axis_tlast;
            from     <= from - dist_t'(n);
            to       <= to - dist_t'(n);
            if (armed) acc <= acc_now;
            if (last) begin
                armed <= 1'b0;
                done  <= 1'b1;
                sum   <= with_init[15:0] + 16'(with_init[16]);
                csum  <= ~(with_init[15:0] + 16'(with_init[16]));
            end
        end
        if (arm) begin
            armed  <= 1'b1;
            odd    <= start[0];
            init_q <= init;
            acc    <= '0;
            from   <= dist_t'({2'b00, start}) - dist_t'({2'b00, next_base});
            to     <= dist_t'({2'b00, start}) + dist_t'({2'b00, len}) - dist_t'({2'b00, next_base});
        end
        if (rst) begin
            in_frame <= 1'b0;
            nbytes   <= '0;
            armed    <= 1'b0;
            done     <= 1'b0;
        end
    end

endmodule

`default_nettype wire
