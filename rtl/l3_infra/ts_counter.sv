// Free-running timestamp counter: the time base for frame timestamps and the event log.
//
// Counts cycles of clk. Readers convert to time with the clock frequency (161.13 MHz on the hot
// path), so the count is exact and needs no fractional step.
//   load       : count takes load_value on the next cycle, then keeps counting from there
//   snap       : snap_value captures the count of this cycle, so a wide value can be read in parts
// Parameters : WIDTH (default 64: 3600 years at 161 MHz)
// Latency    : count and snap_value are registered; load and snap act after one edge
// Back-press.: none
// Resources  : 2 x WIDTH flip-flops, one WIDTH-bit adder

`default_nettype none

module ts_counter #(
    parameter int unsigned WIDTH = 64
) (
    input  wire              clk,
    input  wire              rst,
    input  wire              load,
    input  wire  [WIDTH-1:0] load_value,
    input  wire              snap,
    output logic [WIDTH-1:0] count,
    output logic [WIDTH-1:0] snap_value
);

    always_ff @(posedge clk) begin
        count <= load ? load_value : count + WIDTH'(1);
        if (snap) snap_value <= count;
        if (rst) begin
            count      <= '0;
            snap_value <= '0;
        end
    end

endmodule

`default_nettype wire
