// Removes the FCS from a received frame and puts the FCS verdict on the frame's last beat.
//
// Input: a lane-0 aligned stream that still carries its 4 FCS bytes (eth_rx_deframe's m_axis,
// possibly ending in a null beat), and the verdict side band (eth_rx_fcs), which comes exactly
// 2 cycles after the input's last beat. Output: the same frame without the FCS; tuser on the last
// beat is set if the FCS was bad or the frame was cut short.
// Each beat is held until the next one shows whether it is the frame's last data beat; the last
// beat is held until the verdict. This is for store-and-forward consumers (host path, checkers);
// the hot path reads frames before this point.
// After a frame that ends normally, the next frame's first beat comes at least 2 cycles after its
// last beat (eth_rx_deframe drops a start that would come sooner), so the next frame's second
// beat, which sends its first, comes after the verdict and the last beat leaves first. A frame cut
// short (by a start block, an error, or too short to hold its FCS) is bad whatever the verdict,
// and the next frame's beats may follow at once; its last beat leaves in the next cycle. Its
// verdict still comes, after that, and is skipped: a count of the verdicts owed to frames already
// sent keeps the next frame from taking it.
// Parameters : none
// Latency    : beat k out 1 cycle after beat k + 1 arrives; the last beat 3 cycles after the input's
//              (2 cycles for a frame cut short)
// Back-press.: none
// Resources  : about 220 flip-flops

`default_nettype none

module eth_rx_strip_fcs (
    input  wire         clk,
    input  wire         rst,

    input  wire  [63:0] s_axis_tdata,
    input  wire  [7:0]  s_axis_tkeep,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tuser,
    input  wire         fcs_valid,
    input  wire         fcs_bad,

    output logic [63:0] m_axis_tdata,
    output logic [7:0]  m_axis_tkeep,
    output logic        m_axis_tvalid,
    output logic        m_axis_tlast,
    output logic        m_axis_tuser
);

    function automatic logic [7:0] keep(input int unsigned n);
        return 8'((32'd1 << n) - 1);
    endfunction

    logic        held;            // a full beat waiting for its successor
    logic [63:0] held_data;
    logic        final_pending;   // the frame's last data beat, waiting for the verdict
    logic [63:0] final_data;
    logic [7:0]  final_keep;
    logic        final_cut;       // cut short: bad, and sent without waiting for the verdict
    logic [1:0]  owed;            // verdicts still to come for frames already sent as cut

    wire [3:0] n         = 4'($countones(s_axis_tkeep));
    wire       skip      = fcs_valid && owed != '0;
    wire       send_last = final_pending && (final_cut || (fcs_valid && !skip));

    always_ff @(posedge clk) begin
        m_axis_tvalid <= 1'b0;
        m_axis_tlast  <= 1'b0;
        m_axis_tuser  <= 1'b0;
        // Send the pending last beat first, so that a new frame's last beat arriving in the same
        // cycle (a runt straight after a cut frame) becomes pending rather than being cleared.
        if (send_last) begin
            m_axis_tvalid <= 1'b1;
            m_axis_tdata  <= final_data;
            m_axis_tkeep  <= final_keep;
            m_axis_tlast  <= 1'b1;
            m_axis_tuser  <= final_cut || fcs_bad;
            final_pending <= 1'b0;
        end
        owed <= owed + 2'(send_last && final_cut) - 2'(skip);
        if (s_axis_tvalid) begin
            if (held && (!s_axis_tlast || n >= 4'd5)) begin
                m_axis_tvalid <= 1'b1;
                m_axis_tdata  <= held_data;
                m_axis_tkeep  <= '1;
            end
            if (!s_axis_tlast) begin
                held      <= 1'b1;
                held_data <= s_axis_tdata;
            end else begin
                held          <= 1'b0;
                final_pending <= 1'b1;
                if (n >= 4'd5) begin
                    // The FCS is wholly in this beat; n - 4 data bytes remain.
                    final_data <= s_axis_tdata;
                    final_keep <= keep(32'(n) - 4);
                    final_cut  <= s_axis_tuser;
                end else begin
                    // 4 - n FCS bytes are at the end of the held beat, which becomes the last.
                    final_data <= held_data;
                    final_keep <= held ? keep(4 + 32'(n)) : '0;
                    final_cut  <= s_axis_tuser || !held;
                end
            end
        end
        if (rst) begin
            held          <= 1'b0;
            final_pending <= 1'b0;
            owed          <= '0;
            m_axis_tvalid <= 1'b0;
        end
    end

endmodule

`default_nettype wire
