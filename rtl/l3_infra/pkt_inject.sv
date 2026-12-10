// Frame injector: sends a stored frame on an AXI4-Stream port a set number of times.
//
// The host writes the frame, 8 bytes per word with byte 0 in bits [7:0], through the write port
// in its own clock (wr_clk) while the injector is idle. A start pulse in clk then sends the first
// len bytes of the buffer count times, with gap idle cycles after each frame. Within a frame
// tvalid stays high (the MAC treats a gap as an aborted frame), and a beat is held while tready is
// low. The buffer is LUTRAM read asynchronously, so beats follow each other without bubbles.
// len (1 .. 8 x WORDS), count and gap must not change while busy. A start with len outside that
// range is ignored: the beat counter only spans the buffer, so a longer frame would never end.
// Parameters : WORDS (buffer size in 8-byte words, power of 2)
// Latency    : beat 0 valid in the cycle after start
// Back-press.: m_axis_tready; start is ignored while busy
// Resources  : WORDS x 64 LUTRAM bits, about 60 flip-flops

`default_nettype none

module pkt_inject #(
    parameter int unsigned WORDS = 256
) (
    input  wire                      wr_clk,
    input  wire                      wr_en,
    input  wire  [$clog2(WORDS)-1:0] wr_addr,
    input  wire  [63:0]              wr_data,

    input  wire                      clk,
    input  wire                      rst,
    input  wire                      start,
    input  wire  [15:0]              len,
    input  wire  [15:0]              count,
    input  wire  [15:0]              gap,
    output logic                     busy,

    output logic [63:0]              m_axis_tdata,
    output logic [7:0]               m_axis_tkeep,
    output logic                     m_axis_tvalid,
    output logic                     m_axis_tlast,
    output logic                     m_axis_tuser,
    input  wire                      m_axis_tready
);

    localparam int unsigned AW = $clog2(WORDS);

    (* ram_style = "distributed" *) logic [63:0] buffer [WORDS];

    always_ff @(posedge wr_clk) begin
        if (wr_en) buffer[wr_addr] <= wr_data;
    end

    logic [AW-1:0] beat;
    logic [15:0]   sent, idle;  // frames sent; idle cycles still to wait before the next

    // Beats in the frame and the bytes in its last beat (1..8).
    wire [12:0] last_beat  = 13'((len - 16'd1) >> 3);
    wire [3:0]  last_bytes = 4'(((len - 16'd1) & 16'd7) + 16'd1);
    wire        at_last    = 13'(beat) == last_beat;
    wire        len_ok     = len != '0 && 32'(len) <= 32'(8 * WORDS);

    assign m_axis_tdata = buffer[beat];
    assign m_axis_tkeep = at_last ? 8'((9'd1 << last_bytes) - 9'd1) : 8'hFF;
    assign m_axis_tlast = at_last;
    assign m_axis_tuser = 1'b0;

    always_ff @(posedge clk) begin
        if (m_axis_tvalid && m_axis_tready) begin
            beat <= beat + 1'b1;
            if (at_last) begin
                beat <= '0;
                sent <= sent + 16'd1;
                if (sent + 16'd1 == count) begin
                    busy          <= 1'b0;
                    m_axis_tvalid <= 1'b0;
                end else if (gap != '0) begin
                    m_axis_tvalid <= 1'b0;
                    idle          <= gap - 16'd1;
                end
            end
        end else if (busy && !m_axis_tvalid) begin
            if (idle == '0) m_axis_tvalid <= 1'b1;
            else idle <= idle - 16'd1;
        end
        if (start && !busy && count != '0 && len_ok) begin
            busy          <= 1'b1;
            beat          <= '0;
            sent          <= '0;
            idle          <= '0;
            m_axis_tvalid <= 1'b1;
        end
        if (rst) begin
            busy          <= 1'b0;
            m_axis_tvalid <= 1'b0;
            beat          <= '0;
        end
    end

endmodule

`default_nettype wire
