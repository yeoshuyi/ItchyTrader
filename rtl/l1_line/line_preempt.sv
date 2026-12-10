// Ends the frame on the wire early, so another frame can take the port.
//
// The sink is a MAC that aborts a frame when tvalid drops inside it: it sends an error block (the
// frame is invalid on the wire), then drops beats until one with tlast, then keeps the minimum gap.
// This module follows the sink's frame state from its started and aborted pulses and the output's
// last-beat handshakes, and on start steps through the cut:
//   1. active: the output presents no data, so the sink aborts at its next enabled cycle (if it
//      never started the frame, there is nothing to cut);
//   2. send_last: once the sink has aborted, the output presents one dummy beat with tlast, which
//      ends the sink's drop;
//   3. done (one cycle): the sink is out of the frame; the next frame may be presented.
// Parameters : none
// Latency    : done 1 cycle after the dummy beat is taken (2 cycles after start if the sink never
//              started the frame)
// Back-press.: the dummy beat waits for the sink's tready
// Resources  : about 5 flip-flops

`default_nettype none

module line_preempt (
    input  wire  clk,
    input  wire  rst,
    input  wire  start,          // begin a cut (one cycle)
    input  wire  sink_started,   // the sink took a frame start
    input  wire  sink_aborted,   // the sink sent an error block
    input  wire  last_taken,     // the output's beat with tlast was taken
    output logic active,         // cutting: the output must present no data (except send_last)
    output logic send_last,      // present the dummy last beat
    output logic done,
    output logic sink_idle       // the sink is between frames (as of the last cycle)
);

    typedef enum logic [1:0] {SINK_IDLE, SINK_IN, SINK_DROP} sink_t;
    sink_t sink;

    // Where the sink is: inside a frame from its start to its last beat, or dropping after an abort.
    always_ff @(posedge clk) begin
        if (sink_started) sink <= SINK_IN;
        if (sink_aborted) sink <= SINK_DROP;
        if (last_taken)   sink <= SINK_IDLE;
        if (rst)          sink <= SINK_IDLE;
    end

    logic cutting;
    assign sink_idle = sink == SINK_IDLE;
    assign active    = cutting;
    assign send_last = cutting && sink == SINK_DROP;

    always_ff @(posedge clk) begin
        done <= 1'b0;
        if (start) cutting <= 1'b1;
        if (cutting && (sink == SINK_IDLE || (send_last && last_taken))) begin
            cutting <= 1'b0;
            done    <= 1'b1;
        end
        if (rst) begin
            cutting <= 1'b0;
            done    <= 1'b0;
        end
    end

endmodule

`default_nettype wire
