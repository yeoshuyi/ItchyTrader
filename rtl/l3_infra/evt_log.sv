// Event log: a ring of 64-byte records that the host drains, written without ever stalling the
// logic that produces them.
//
// One record per cycle at most (log_valid with log_record); a record that finds the ring full is
// dropped and counted. Each record is one 512-bit RAM word, so a record is written in one cycle.
// The host side runs in host_clk: it reads the ring 64 bits at a time (word k of record r at
// host_rd_addr = 8r + k, byte 0 of the record in bits [7:0] of word 0), sees host_head (records
// written, wrapping at 2 x SLOTS) and host_drops, and writes host_tail when it has finished with
// records. host_tail may advance by many records at once; it must never move backwards.
// Parameters : SLOTS (records, power of 2)
// Latency    : a record is readable once host_head has moved past it, about 4 host_clk cycles
//              after log_valid; host_rd_data 1 host_clk cycle after host_rd_en
// Back-press.: none
// Resources  : SLOTS x 512 bits of block RAM, ring_writer, three index crossings

`default_nettype none

module evt_log #(
    parameter int unsigned SLOTS = 1024,
    localparam int unsigned IW   = $clog2(SLOTS)
) (
    input  wire              clk,
    input  wire              rst,
    input  wire              log_valid,
    input  wire  [511:0]     log_record,

    input  wire              host_clk,
    input  wire              host_rst,
    input  wire              host_rd_en,
    input  wire  [IW+2:0]    host_rd_addr,
    output logic [63:0]      host_rd_data,
    output logic [IW:0]      host_head,
    input  wire  [IW:0]      host_tail,
    output logic [31:0]      host_drops
);

    logic [IW:0]   head, tail;
    logic          we;
    logic [IW-1:0] waddr;
    logic [511:0]  wdata, record;
    logic [31:0]   drops;
    logic [2:0]    lane;

    ring_writer #(.W(512), .SLOTS(SLOTS), .SLOT_WORDS(1)) writer_i (
        .clk(clk), .rst(rst), .frame_rst(1'b0), .in_valid(log_valid), .in_data(log_record),
        .in_last(1'b1),
        .in_hdr(1'b0), .tail(tail), .head(head), .ram_we(we), .ram_addr(waddr), .ram_data(wdata),
        .hdr_we(), .hdr_addr(), .hdr_data(), .drops(drops), .oversize()
    );

    ram_dp #(.W(512), .DEPTH(SLOTS)) ram_i (
        .wr_clk(clk), .wr_en(we), .wr_addr(waddr), .wr_data(wdata),
        .rd_clk(host_clk), .rd_en(host_rd_en), .rd_addr(host_rd_addr[IW+2:3]), .rd_data(record)
    );

    always_ff @(posedge host_clk) if (host_rd_en) lane <= host_rd_addr[2:0];
    assign host_rd_data = record[64*lane +: 64];

    bsp_cdc_gray_count #(.WIDTH(IW + 1)) head_cdc_i (
        .src_clk(clk), .src_count(head), .dst_clk(host_clk), .dst_count(host_head)
    );
    bsp_cdc_gray_count #(.WIDTH(32)) drops_cdc_i (
        .src_clk(clk), .src_count(drops), .dst_clk(host_clk), .dst_count(host_drops)
    );
    ring_index_cdc #(.W(IW + 1)) tail_cdc_i (
        .src_clk(host_clk), .src_rst(host_rst), .src_index(host_tail), .dst_clk(clk),
        .dst_index(tail)
    );

endmodule

`default_nettype wire
