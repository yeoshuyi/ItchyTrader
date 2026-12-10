// Single-clock first-word-fall-through FIFO in distributed RAM.
//
// rd_data shows the oldest entry whenever empty is low; rd_en takes it. A write when full is
// dropped and reported on overflow (one cycle), so the writer can count or flag it; a read when
// empty is ignored. A write and a read in the same cycle are both taken, also when full.
// Parameters : WIDTH (bits per entry), DEPTH (entries, power of 2, at least 2)
// Latency    : a write shows on rd_data in the next cycle
// Back-press.: full; the FIFO never stalls a writer, it drops and reports
// Resources  : DEPTH x WIDTH LUTRAM bits, 2 x (log2(DEPTH) + 1) flip-flops

`default_nettype none

module fifo_sync #(
    parameter int unsigned WIDTH = 8,
    parameter int unsigned DEPTH = 16
) (
    input  wire              clk,
    input  wire              rst,
    input  wire              wr_en,
    input  wire  [WIDTH-1:0] wr_data,
    output logic             full,
    output logic             overflow,
    input  wire              rd_en,
    output logic [WIDTH-1:0] rd_data,
    output logic             empty,
    output logic [$clog2(DEPTH):0] count
);

    if (DEPTH < 2 || (DEPTH & (DEPTH - 1)) != 0) begin : g_bad_depth
        $error("fifo_sync: DEPTH must be a power of 2, at least 2");
    end

    localparam int unsigned AW = $clog2(DEPTH);

    (* ram_style = "distributed" *) logic [WIDTH-1:0] mem [DEPTH];
    logic [AW:0] wr_ptr, rd_ptr;

    wire do_read  = rd_en && !empty;
    wire do_write = wr_en && (!full || do_read);

    assign count    = wr_ptr - rd_ptr;
    assign empty    = wr_ptr == rd_ptr;
    assign full     = count == (AW + 1)'(DEPTH);
    assign overflow = wr_en && !do_write;
    assign rd_data  = mem[rd_ptr[AW-1:0]];

    always_ff @(posedge clk) begin
        if (do_write) begin
            mem[wr_ptr[AW-1:0]] <= wr_data;
            wr_ptr              <= wr_ptr + 1'b1;
        end
        if (do_read) rd_ptr <= rd_ptr + 1'b1;
        if (rst) begin
            wr_ptr <= '0;
            rd_ptr <= '0;
        end
    end

endmodule

`default_nettype wire
