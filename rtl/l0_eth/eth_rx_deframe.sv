// Receive framing on descrambled 66-bit blocks: the low-latency replacement for an XGMII MAC.
//
// Two views of every frame, both without holding data for the FCS:
//   early_* : the input block's frame bytes in the same cycle the block arrives (combinational from
//             the input plus registered frame context), for taps that need a few bytes as soon as
//             they land. Lane i of early_bytes is frame byte 8 * early_blk + i - 4 * early_shift.
//             early_prev holds the previous block's bytes, so a field of up to 9 bytes that ends in
//             this block is visible in {early_bytes, early_prev}.
//   m_axis  : the frame aligned to lane 0, registered, FCS included (the last 4 bytes). tlast marks
//             the last byte; when a frame ends exactly on a block boundary the last beat is a null
//             beat (tkeep = 0). tuser on the last beat marks a frame cut short by a start, an error
//             or an unexpected control block. The FCS verdict comes later from eth_rx_fcs.
// sof pulses with every start block, bad_block with every invalid block (for error counters).
// A frame may start in lane 0 or lane 4. For a lane-4 start, beat k needs the low half of block
// k + 1, so it is sent one block later than for a lane-0 start; the early view has no such delay.
// A lane-4 frame that ends in lanes 5..7 sends its last beat one cycle after its terminate block.
// A lane-0 start in the very next block (a gap of 1..3 bytes, below the 802.3 minimum) would bring
// the next frame's beats too close behind it for eth_rx_strip_fcs, so that start is dropped with
// its frame and counted as a bad block, with no sof. After any other frame that ends normally, the
// next frame's first beat comes at least 2 cycles after its last beat.
// lock is block lock in this clock. A receive reset drops it without any invalid block crossing,
// and the blocks after relock belong to another frame; so while lock is low, a frame still open
// in a cycle with no input block is cut.
// Parameters : none
// Latency    : early_* 0 cycles; m_axis beat k 1 cycle after block k (lane 0) or k + 1 (lane 4)
// Back-press.: none; in_valid may have arbitrary gaps and m_axis_tvalid follows them
// Resources  : about 250 flip-flops

`default_nettype none

module eth_rx_deframe (
    input  wire         clk,
    input  wire         rst,
    input  wire         lock,       // block lock, synchronised to clk

    input  wire         in_valid,
    input  wire  [1:0]  in_header,
    input  wire  [63:0] in_payload,

    output logic        sof,
    output logic        bad_block,
    output logic        early_valid,
    output logic [63:0] early_bytes,
    output logic [63:0] early_prev,
    output logic [11:0] early_blk,
    output logic        early_shift,
    output logic        early_last,
    output logic [2:0]  early_n,

    output logic [63:0] m_axis_tdata,
    output logic [7:0]  m_axis_tkeep,
    output logic        m_axis_tvalid,
    output logic        m_axis_tlast,
    output logic        m_axis_tuser
);

    logic        is_data, is_start0, is_start4, is_term, is_bad;
    logic [2:0]  term_n;
    logic [63:0] bytes;

    eth_rx_blocktype blocktype_i (
        .header(in_header), .payload(in_payload),
        .is_data(is_data), .is_start0(is_start0), .is_start4(is_start4), .is_term(is_term),
        .term_n(term_n), .is_bad(is_bad), .bytes(bytes)
    );

    logic        in_frame;
    logic        shift;
    logic [11:0] blk;
    logic [63:0] prev;
    logic [31:0] held;          // upper half of the previous block (lane-4 frames)
    logic        tail_pending;  // second last beat of a lane-4 frame that ends in lanes 5..7
    logic [31:0] tail_data;
    logic [2:0]  tail_n;
    logic        after_tail;    // the last block ended a lane-4 frame that has a tail beat

    wire too_soon = is_start0 && after_tail;
    wire start    = (is_start0 && !after_tail) || is_start4;

    assign sof         = in_valid && start;
    assign bad_block   = in_valid && (is_bad || too_soon);
    assign early_valid = in_valid && in_frame && (is_data || is_term);
    assign early_bytes = bytes;
    assign early_prev  = prev;
    assign early_blk   = blk;
    assign early_shift = shift;
    assign early_last  = is_term;
    assign early_n     = term_n;

    function automatic logic [7:0] keep(input int unsigned n);
        return 8'((32'd1 << n) - 1);
    endfunction

    always_ff @(posedge clk) begin
        m_axis_tvalid <= 1'b0;
        m_axis_tlast  <= 1'b0;
        m_axis_tuser  <= 1'b0;
        if (tail_pending) begin
            m_axis_tvalid <= 1'b1;
            m_axis_tdata  <= {32'd0, tail_data};
            m_axis_tkeep  <= keep(32'(tail_n));
            m_axis_tlast  <= 1'b1;
            tail_pending  <= 1'b0;
        end
        if (in_valid) begin
            after_tail <= 1'b0;
            if (in_frame && is_data) begin
                if (!shift) begin
                    m_axis_tvalid <= 1'b1;
                    m_axis_tdata  <= bytes;
                    m_axis_tkeep  <= '1;
                end else if (blk != '0) begin
                    m_axis_tvalid <= 1'b1;
                    m_axis_tdata  <= {bytes[31:0], held};
                    m_axis_tkeep  <= '1;
                end
                held <= bytes[63:32];
                prev <= bytes;
                if (blk != '1) blk <= blk + 1'b1;
            end else if (in_frame && is_term) begin
                in_frame      <= 1'b0;
                m_axis_tvalid <= 1'b1;
                m_axis_tlast  <= 1'b1;
                if (!shift) begin
                    m_axis_tdata <= bytes;
                    m_axis_tkeep <= keep(32'(term_n));
                end else if (blk == '0) begin
                    // Fewer than 4 bytes after a lane-4 start: not a frame.
                    m_axis_tkeep <= '0;
                    m_axis_tuser <= 1'b1;
                end else if (term_n <= 3'd4) begin
                    m_axis_tdata <= {bytes[31:0], held};
                    m_axis_tkeep <= keep(4 + 32'(term_n));
                end else begin
                    m_axis_tdata <= {bytes[31:0], held};
                    m_axis_tkeep <= '1;
                    m_axis_tlast <= 1'b0;
                    tail_pending <= 1'b1;
                    after_tail   <= 1'b1;
                    tail_data    <= bytes[63:32];
                    tail_n       <= term_n - 3'd4;
                end
            end else if (in_frame) begin
                // A start, an error or a control block inside a frame cuts it short.
                m_axis_tvalid <= 1'b1;
                m_axis_tkeep  <= '0;
                m_axis_tlast  <= 1'b1;
                m_axis_tuser  <= 1'b1;
                in_frame      <= start;
                shift         <= is_start4;
                blk           <= '0;
            end else if (start) begin
                in_frame <= 1'b1;
                shift    <= is_start4;
                blk      <= '0;
            end
        end else if (!lock && in_frame) begin
            // Lock lost with no invalid block: blocks stopped crossing in the middle of a frame.
            m_axis_tvalid <= 1'b1;
            m_axis_tkeep  <= '0;
            m_axis_tlast  <= 1'b1;
            m_axis_tuser  <= 1'b1;
            in_frame      <= 1'b0;
        end
        if (rst) begin
            in_frame      <= 1'b0;
            tail_pending  <= 1'b0;
            after_tail    <= 1'b0;
            m_axis_tvalid <= 1'b0;
            blk           <= '0;
        end
    end

endmodule

`default_nettype wire
