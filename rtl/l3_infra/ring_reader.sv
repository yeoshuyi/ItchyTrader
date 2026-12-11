// Reads records out of a ring of slots (written by the host) and streams each one with no gap.
//
// Each slot has a header whose bits [15:0] give the record's length in bytes; its data starts at
// word slot * SLOT_WORDS. While head is ahead of tail, the reader takes the oldest record: reads
// its header, then its words, one per cycle into a small FIFO. A record's words are read every
// cycle from its start (pausing only when the FIFO is full, which only an output stall causes) and
// arrive a fixed time later, so once the first beat is out the FIFO never runs dry: tvalid stays
// high from the first beat to the last, as the transmit mux requires. tkeep marks the bytes of the
// last beat; m_hdr shows the header for the whole record. tail advances when the last beat is
// taken, which frees the slot. A record of length 0, or longer than a slot, is skipped and counted
// (bad_records). frame_rst abandons a record in progress, which is then read again from its start,
// and keeps tail and the count (a reset of the sink alone); rst clears everything.
// Parameters : W (bits per word), SLOTS, SLOT_WORDS (powers of 2), HDR_W (at least 16)
// Latency    : first beat 4 cycles after head moves past the record
// Back-press.: m_axis_tready
// Resources  : an 8-deep FIFO of W + 1 bits, about 60 + HDR_W flip-flops

`default_nettype none

module ring_reader #(
    parameter int unsigned W          = 64,
    parameter int unsigned SLOTS      = 64,
    parameter int unsigned SLOT_WORDS = 256,
    parameter int unsigned HDR_W      = 128,
    localparam int unsigned IW        = $clog2(SLOTS),
    localparam int unsigned OW        = $clog2(SLOT_WORDS),
    localparam int unsigned B         = W / 8
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 frame_rst,

    input  wire  [IW:0]         head,
    output logic [IW:0]         tail,

    output logic                ram_rd_en,
    output logic [IW+OW-1:0]    ram_rd_addr,
    input  wire  [W-1:0]        ram_rd_data,
    output logic                hdr_rd_en,
    output logic [IW-1:0]       hdr_rd_addr,
    input  wire  [HDR_W-1:0]    hdr_rd_data,

    output logic [W-1:0]        m_axis_tdata,
    output logic [B-1:0]        m_axis_tkeep,
    output logic                m_axis_tvalid,
    input  wire                 m_axis_tready,
    output logic                m_axis_tlast,
    output logic [HDR_W-1:0]    m_hdr,

    output logic [31:0]         bad_records
);

    typedef enum logic [1:0] {S_IDLE, S_HDR, S_DATA} state_t;
    state_t state;

    logic [OW:0]  fetched, words;   // words read from the RAM / in the record
    logic [1:0]   inflight;         // reads whose data hasn't reached the FIFO
    logic         rd_q;             // a read was issued last cycle (its data arrives now)
    logic         last_q;
    logic [W:0]   fifo_out;
    logic         fifo_empty;
    logic [3:0]   fifo_count;
    logic [$clog2(B):0] last_bytes;

    wire [15:0]   len       = hdr_rd_data[15:0];
    wire [16:0]   len_words = (17'(len) + 17'(B - 1)) / 17'(B);
    wire          take      = m_axis_tvalid && m_axis_tready;
    wire          room      = 5'(fifo_count) + 5'(inflight) < 5'd8;

    assign hdr_rd_en   = state == S_IDLE && head != tail;
    assign hdr_rd_addr = tail[IW-1:0];
    assign ram_rd_en   = state == S_DATA && fetched < words && room;
    assign ram_rd_addr = {tail[IW-1:0], fetched[OW-1:0]};

    fifo_sync #(.WIDTH(W + 1), .DEPTH(8)) fifo_i (
        .clk(clk), .rst(rst || frame_rst || state == S_IDLE), .wr_en(rd_q),
        .wr_data({last_q, ram_rd_data}), .full(), .overflow(), .rd_en(take),
        .rd_data(fifo_out), .empty(fifo_empty), .count(fifo_count)
    );

    assign m_axis_tvalid = state == S_DATA && !fifo_empty && !frame_rst;
    assign m_axis_tdata  = fifo_out[W-1:0];
    assign m_axis_tlast  = fifo_out[W];
    assign m_axis_tkeep  = m_axis_tlast ? B'((B + 1)'(1) << last_bytes) - 1'b1 : '1;

    always_ff @(posedge clk) begin
        rd_q   <= ram_rd_en;
        last_q <= ram_rd_en && fetched + 1'b1 == words;
        inflight <= inflight + 2'(ram_rd_en) - 2'(rd_q);
        unique case (state)
            S_IDLE: if (hdr_rd_en) state <= S_HDR;
            S_HDR: begin
                // The header arrived: start fetching, or skip a record that can't be sent.
                m_hdr      <= hdr_rd_data;
                words      <= (OW + 1)'(len_words);
                last_bytes <= len[$clog2(B)-1:0] == '0 ? ($clog2(B) + 1)'(B)
                                                       : ($clog2(B) + 1)'(len[$clog2(B)-1:0]);
                fetched    <= '0;
                if (len == '0 || len_words > 17'(SLOT_WORDS)) begin
                    bad_records <= bad_records + 32'd1;
                    tail        <= tail + 1'b1;
                    state       <= S_IDLE;
                end else begin
                    state <= S_DATA;
                end
            end
            default: begin  // S_DATA
                if (ram_rd_en) fetched <= fetched + 1'b1;
                if (take && m_axis_tlast) begin
                    tail  <= tail + 1'b1;
                    state <= S_IDLE;
                end
            end
        endcase
        if (frame_rst) begin
            state    <= S_IDLE;
            inflight <= '0;
            rd_q     <= 1'b0;
        end
        if (rst) begin
            state       <= S_IDLE;
            tail        <= '0;
            inflight    <= '0;
            rd_q        <= 1'b0;
            bad_records <= '0;
        end
    end

endmodule

`default_nettype wire
