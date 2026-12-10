// Latency meter: lat_probe and lat_stats in the measured clock, controlled and read from a host
// clock.
//
// start and stop are events in clk; their distances in clk cycles feed the statistics. The host
// side runs in host_clk: freeze, clear and bin_sel cross into clk, and the results cross back,
// all through cdc_hold_bus, so the host reads them only while frozen (or after clear, once
// busy is low). clear is a level: hold it high, then release it to start counting afresh.
// Parameters : DEPTH (starts in flight), W (sample width), BINS (histogram bins), CW (count
//              width), SW (sum width)
// Latency    : results reach host_clk 2-3 host cycles after they settle in clk
// Back-press.: none
// Resources  : lat_probe, lat_stats and 2 x (log2(BINS) + 2 x W + 2 x CW + SW + 4) synchroniser
//              flip-flops

`default_nettype none

module lat_meter #(
    parameter int unsigned DEPTH = 16,
    parameter int unsigned W     = 16,
    parameter int unsigned BINS  = 256,
    parameter int unsigned CW    = 32,
    parameter int unsigned SW    = 48
) (
    input  wire                     clk,
    input  wire                     rst,
    input  wire                     start,
    input  wire                     stop,

    input  wire                     host_clk,
    input  wire                     host_freeze,
    input  wire                     host_clear,
    input  wire  [$clog2(BINS)-1:0] host_bin_sel,
    output logic [W-1:0]            host_min,
    output logic [W-1:0]            host_max,
    output logic [CW-1:0]           host_count,
    output logic [SW-1:0]           host_sum,
    output logic [CW-1:0]           host_bin_count,
    output logic                    host_unmatched,
    output logic                    host_busy
);

    localparam int unsigned BW = $clog2(BINS);
    localparam int unsigned RW = 2 * W + 2 * CW + SW + 2;

    logic          freeze, clear, sample_valid, unmatched, busy;
    logic [BW-1:0] bin_sel;
    logic [W-1:0]  sample, min, max;
    logic [CW-1:0] count, bin_count;
    logic [SW-1:0] sum;

    cdc_hold_bus #(.W(BW + 2)) ctrl_i (
        .dst_clk(clk), .d({host_freeze, host_clear, host_bin_sel}), .q({freeze, clear, bin_sel})
    );

    lat_probe #(.DEPTH(DEPTH), .W(W)) probe_i (
        .clk(clk), .rst(rst), .clear(clear), .start(start), .stop(stop),
        .sample_valid(sample_valid), .sample(sample), .unmatched(unmatched)
    );

    lat_stats #(.W(W), .BINS(BINS), .CW(CW), .SW(SW)) stats_i (
        .clk(clk), .rst(rst), .clear(clear), .freeze(freeze), .busy(busy),
        .sample_valid(sample_valid), .sample(sample),
        .min(min), .max(max), .count(count), .sum(sum), .bin_sel(bin_sel), .bin_count(bin_count)
    );

    cdc_hold_bus #(.W(RW)) result_i (
        .dst_clk(host_clk),
        .d({min, max, count, sum, bin_count, unmatched, busy}),
        .q({host_min, host_max, host_count, host_sum, host_bin_count, host_unmatched, host_busy})
    );

endmodule

`default_nettype wire
