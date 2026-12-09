// Latency statistics: minimum, maximum, count, sum and a histogram of samples.
//
// The histogram has one bin per sample value 0 .. BINS-2; the last bin counts every larger
// sample. It is a block RAM updated read-modify-write over two cycles, with the result forwarded
// so samples in back-to-back cycles to the same bin all count. The host reads a bin while frozen:
// the RAM's read port then serves bin_sel instead of the samples (one read and one write port).
//   freeze : while high, samples are ignored, so the host can read a consistent set
//   clear  : starts a sweep that zeroes every bin (busy for BINS cycles, samples ignored) and
//            resets min (all ones), max, count and sum
// Parameters : W (sample width), BINS (histogram bins, power of 2), CW (count and bin width),
//              SW (sum width)
// Latency    : min/max/count/sum 1 cycle after the sample; bins 2 cycles after; while frozen,
//              bin_count is bin bin_sel's count 1 cycle after bin_sel
// Back-press.: none; samples during freeze or busy are not counted
// Resources  : BINS x CW block RAM bits, about 2 x W + CW + SW + 2 x log2(BINS) flip-flops

`default_nettype none

module lat_stats #(
    parameter int unsigned W    = 16,
    parameter int unsigned BINS = 256,
    parameter int unsigned CW   = 32,
    parameter int unsigned SW   = 48
) (
    input  wire                     clk,
    input  wire                     rst,
    input  wire                     clear,
    input  wire                     freeze,
    output logic                    busy,

    input  wire                     sample_valid,
    input  wire  [W-1:0]            sample,

    output logic [W-1:0]            min,
    output logic [W-1:0]            max,
    output logic [CW-1:0]           count,
    output logic [SW-1:0]           sum,

    input  wire  [$clog2(BINS)-1:0] bin_sel,
    output logic [CW-1:0]           bin_count
);

    localparam int unsigned BW = $clog2(BINS);

    (* ram_style = "block" *) logic [CW-1:0] hist [BINS];

    wire          take = sample_valid && !freeze && !busy;
    wire [BW-1:0] bin  = sample >= W'(BINS - 1) ? BW'(BINS - 1) : BW'(sample);

    // Stage 1: the bin's old count has been read; stage 2: its new count is written.
    logic          s1_valid, wr_valid;
    logic [BW-1:0] s1_bin, wr_bin, sweep;
    logic [CW-1:0] rd_count, wr_count;

    wire [BW-1:0] rd_addr = freeze ? bin_sel : bin;
    wire [CW-1:0] base    = (wr_valid && wr_bin == s1_bin) ? wr_count : rd_count;

    assign bin_count = rd_count;

    always_ff @(posedge clk) begin
        rd_count <= hist[rd_addr];
        s1_valid <= take;
        s1_bin   <= bin;
        wr_valid <= s1_valid;
        wr_bin   <= s1_bin;
        wr_count <= base + CW'(1);
        if (busy) begin
            hist[sweep] <= '0;
        end else if (s1_valid) begin
            hist[s1_bin] <= base + CW'(1);
        end

        if (take) begin
            if (sample < min) min <= sample;
            if (sample > max) max <= sample;
            count <= count + CW'(1);
            sum   <= sum + SW'(sample);
        end
        if (busy) begin
            sweep <= sweep + 1'b1;
            if (sweep == BW'(BINS - 1)) busy <= 1'b0;
        end
        if (rst || clear) begin
            busy     <= 1'b1;
            sweep    <= '0;
            s1_valid <= 1'b0;
            wr_valid <= 1'b0;
            min      <= '1;
            max      <= '0;
            count    <= '0;
            sum      <= '0;
        end
    end

endmodule

`default_nettype wire
