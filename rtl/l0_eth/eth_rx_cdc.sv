// Clock crossing for received 66-bit blocks: recovered RX clock (wr) to the shared TX clock (rd).
//
// A small LUTRAM FIFO with gray-coded pointers. The read side has no ready: every block is presented
// first-word-fall-through as soon as its pointer crosses, and is consumed in that cycle, so the
// consumer's first register is the only register after the crossing.
// The FIFO cannot fill in normal use: blocks arrive at most 32 in 33 cycles of a clock within
// +-200 ppm of the read clock, so occupancy returns to 0 or 1 at every gearbox gap. overflow is
// sticky for diagnostics and cleared by wr_rst.
// wr_rst only stops writes; the pointers are never reset across the crossing. rd_rst flushes the
// read side by jumping to the synchronised write pointer, so either side can reset on its own.
// Parameters : DEPTH (power of 2, >= 8: the writer sees the read pointer a full pointer round trip
//              late, up to 2 x (SYNC_STAGES + 1) cycles, and must not mistake that for full),
//              SYNC_STAGES (1 or 2 flip-flops on each pointer crossing; 1 saves a cycle and needs
//              MTBF sign-off from the routed settling time)
// Latency    : write edge -> rd_valid after SYNC_STAGES to SYNC_STAGES + 1 read edges (phase)
// Back-press.: none on either side
// Resources  : DEPTH x 66 LUTRAM bits, 2 x (log2(DEPTH) + 1) x (2 + SYNC_STAGES) flip-flops
// Constraints: set_bus_skew below one read period on wr_gray -> wr_sync[0], and below one write
//              period on rd_gray -> rd_sync[0], so a pointer is never sampled half-updated.
//              With the two clocks in asynchronous clock groups, a set_max_delay is overridden.

`default_nettype none

module eth_rx_cdc #(
    parameter int unsigned DEPTH       = 16,
    parameter int unsigned SYNC_STAGES = 2
) (
    input  wire         wr_clk,
    input  wire         wr_rst,
    input  wire         wr_valid,
    input  wire  [1:0]  wr_header,
    input  wire  [63:0] wr_payload,
    output logic        overflow,

    input  wire         rd_clk,
    input  wire         rd_rst,
    output logic        rd_valid,
    output logic [1:0]  rd_header,
    output logic [63:0] rd_payload
);

    if (DEPTH < 8 || (DEPTH & (DEPTH - 1)) != 0) begin : g_bad_depth
        $error("eth_rx_cdc: DEPTH must be a power of 2, at least 8");
    end
    if (!(SYNC_STAGES inside {1, 2})) begin : g_bad_sync
        $error("eth_rx_cdc: SYNC_STAGES must be 1 or 2");
    end

    localparam int unsigned AW = $clog2(DEPTH);
    localparam int unsigned PW = AW + 1;

    function automatic logic [PW-1:0] to_gray(input logic [PW-1:0] b);
        return b ^ (b >> 1);
    endfunction

    function automatic logic [PW-1:0] from_gray(input logic [PW-1:0] g);
        logic [PW-1:0] b;
        b[PW-1] = g[PW-1];
        for (int i = PW - 2; i >= 0; i--) b[i] = b[i + 1] ^ g[i];
        return b;
    endfunction

    (* ram_style = "distributed" *) logic [65:0] mem [DEPTH];

    // ------------------------------------------------------------------ write side
    logic [PW-1:0] wr_ptr  = '0;
    logic [PW-1:0] wr_gray = '0;
    (* ASYNC_REG = "TRUE" *) logic [PW-1:0] rd_sync [SYNC_STAGES];
    initial for (int i = 0; i < SYNC_STAGES; i++) rd_sync[i] = '0;

    wire [PW-1:0] rd_ptr_w = from_gray(rd_sync[SYNC_STAGES-1]);
    wire          full     = (wr_ptr - rd_ptr_w) == PW'(DEPTH);
    logic         overflow_q = 1'b0;

    assign overflow = overflow_q;

    always_ff @(posedge wr_clk) begin
        rd_sync[0] <= rd_gray;
        for (int i = 1; i < SYNC_STAGES; i++) rd_sync[i] <= rd_sync[i - 1];
        if (wr_valid && !wr_rst) begin
            if (full) begin
                overflow_q <= 1'b1;
            end else begin
                mem[wr_ptr[AW-1:0]] <= {wr_header, wr_payload};
                wr_ptr              <= wr_ptr + 1'b1;
                wr_gray             <= to_gray(wr_ptr + 1'b1);
            end
        end
        if (wr_rst) overflow_q <= 1'b0;
    end

    // ------------------------------------------------------------------ read side
    logic [PW-1:0] rd_ptr  = '0;
    logic [PW-1:0] rd_gray = '0;
    (* ASYNC_REG = "TRUE" *) logic [PW-1:0] wr_sync [SYNC_STAGES];
    initial for (int i = 0; i < SYNC_STAGES; i++) wr_sync[i] = '0;

    wire [PW-1:0] wr_ptr_r = from_gray(wr_sync[SYNC_STAGES-1]);

    assign rd_valid                = !rd_rst && rd_ptr != wr_ptr_r;
    assign {rd_header, rd_payload} = mem[rd_ptr[AW-1:0]];

    always_ff @(posedge rd_clk) begin
        wr_sync[0] <= wr_gray;
        for (int i = 1; i < SYNC_STAGES; i++) wr_sync[i] <= wr_sync[i - 1];
        if (rd_rst) begin
            rd_ptr  <= wr_ptr_r;
            rd_gray <= to_gray(wr_ptr_r);
        end else if (rd_valid) begin
            rd_ptr  <= rd_ptr + 1'b1;
            rd_gray <= to_gray(rd_ptr + 1'b1);
        end
    end

endmodule

`default_nettype wire
