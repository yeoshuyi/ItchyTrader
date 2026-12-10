// Frame-by-frame priority arbiter: the lowest-numbered requesting input wins, and keeps the grant
// until its frame's last beat has been taken (or the grant is released, when its frame is cut).
//
// While no input holds the grant, grant shows the current winner combinationally, so a frame can
// start in the cycle it is requested; a one-beat frame taken in that cycle never holds the grant.
// Parameters : N (inputs)
// Latency    : 0 cycles from req to grant while idle
// Back-press.: none
// Resources  : N + 1 flip-flops, a priority encoder

`default_nettype none

module line_mux_arb #(
    parameter int unsigned N = 4
) (
    input  wire          clk,
    input  wire          rst,
    input  wire  [N-1:0] req,
    input  wire          last_taken,   // the granted input's last beat was taken this cycle
    input  wire          cut,          // drop the grant (its frame is being cut)
    output logic [N-1:0] grant,        // one-hot, or zero
    output logic         busy          // an input holds the grant
);

    logic [N-1:0] held;

    wire [N-1:0] winner = req & (~req + 1'b1);  // lowest set bit

    assign grant = busy ? held : winner;

    always_ff @(posedge clk) begin
        if (!busy) begin
            if (winner != '0 && !last_taken) begin
                busy <= 1'b1;
                held <= winner;
            end
        end else if (last_taken || cut) begin
            busy <= 1'b0;
        end
        if (rst) busy <= 1'b0;
    end

endmodule

`default_nettype wire
