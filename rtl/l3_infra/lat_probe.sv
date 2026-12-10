// Latency probe: the time in cycles from each start event to its matching stop event.
//
// Start and stop events pair up in order (first start with first stop), as frames do on a link
// that neither drops nor reorders them. Each start pushes the current cycle count into a small
// FIFO; each stop pops the oldest and gives sample = now - then. A start and a stop may arrive in
// the same cycle, including the stop that matches that very start (sample 0).
//   unmatched : sticky; a stop arrived with no start waiting, or a start found the FIFO full.
//               After either, pairs may be off by one, so the samples cannot be trusted until
//               clear.
//   clear     : empties the FIFO and clears unmatched.
// Parameters : DEPTH (starts in flight, power of 2), W (cycle counter and sample width)
// Latency    : sample_valid in the cycle after the stop
// Back-press.: none
// Resources  : DEPTH x W LUTRAM bits, about 3 x W + 2 x log2(DEPTH) flip-flops

`default_nettype none

module lat_probe #(
    parameter int unsigned DEPTH = 16,
    parameter int unsigned W     = 16
) (
    input  wire          clk,
    input  wire          rst,
    input  wire          clear,
    input  wire          start,
    input  wire          stop,
    output logic         sample_valid,
    output logic [W-1:0] sample,
    output logic         unmatched
);

    localparam int unsigned AW = $clog2(DEPTH);

    logic [W-1:0]  now;
    logic [W-1:0]  stamps [DEPTH];
    logic [AW:0]   wr_ptr, rd_ptr;

    wire [AW:0] used  = wr_ptr - rd_ptr;
    wire        empty = used == '0;
    wire        full  = used == (AW + 1)'(DEPTH);
    // A stop in the same cycle as a start may match it when nothing older is waiting.
    wire        bypass = stop && start && empty;
    wire        pop    = stop && !empty;
    wire        push   = start && !bypass && (!full || pop);

    always_ff @(posedge clk) begin
        now          <= now + W'(1);
        sample_valid <= pop || bypass;
        sample       <= bypass ? '0 : now - stamps[rd_ptr[AW-1:0]];
        if (push) begin
            stamps[wr_ptr[AW-1:0]] <= now;
            wr_ptr                 <= wr_ptr + 1'b1;
        end
        if (pop) rd_ptr <= rd_ptr + 1'b1;
        if ((stop && empty && !start) || (start && full && !pop)) unmatched <= 1'b1;
        if (rst || clear) begin
            wr_ptr       <= '0;
            rd_ptr       <= '0;
            unmatched    <= 1'b0;
            sample_valid <= 1'b0;
        end
        if (rst) now <= '0;
    end

endmodule

`default_nettype wire
