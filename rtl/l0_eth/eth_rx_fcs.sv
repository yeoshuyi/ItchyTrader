// Ethernet FCS check beside the data path: the frame is never held for it.
//
// Watches a lane-0 aligned frame stream that still carries its FCS (eth_rx_deframe's m_axis) and
// gives one verdict per frame on a side band, a fixed 2 cycles after the frame's last beat:
// fcs_valid pulses, and fcs_bad is set if the CRC residue is wrong or the frame was cut short
// (tuser on its last beat). Frames are reported in order; consumers count tlast to pair them.
// Stage 1 folds whole beats into the running CRC; stage 2 adds the last beat's 0..8 bytes and checks
// the residue, so no single cycle has to do a variable-length CRC and a compare.
// Parameters : none
// Latency    : fcs_valid 2 cycles after the tlast beat
// Back-press.: none; s_axis_tvalid may have arbitrary gaps
// Resources  : about 140 flip-flops; nine CRC XOR networks (one 64-bit, eight 8..64-bit)

`default_nettype none

module eth_rx_fcs (
    input  wire         clk,
    input  wire         rst,
    input  wire  [63:0] s_axis_tdata,
    input  wire  [7:0]  s_axis_tkeep,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tuser,
    output logic        fcs_valid,
    output logic        fcs_bad
);

    localparam logic [31:0] CRC_INIT    = 32'hFFFF_FFFF;
    localparam logic [31:0] CRC_RESIDUE = 32'hDEBB_20E3;   // CRC register after data + valid FCS

    // ------------------------------------------------------------------ stage 1: whole beats
    logic        first = 1'b1;   // the next beat starts a frame
    logic [31:0] crc;
    wire  [31:0] crc_cur = first ? CRC_INIT : crc;
    wire  [31:0] crc_beat;

    bsp_crc32_word #(.DATA_W(64)) crc_beat_i (.crc_in(crc_cur), .data(s_axis_tdata), .crc_out(crc_beat));

    logic        f_valid;
    logic        f_bad;
    logic [31:0] f_crc;
    logic [63:0] f_data;
    logic [3:0]  f_n;

    always_ff @(posedge clk) begin
        f_valid <= 1'b0;
        if (s_axis_tvalid) begin
            if (s_axis_tlast) begin
                f_valid <= 1'b1;
                f_bad   <= s_axis_tuser;
                f_crc   <= crc_cur;
                f_data  <= s_axis_tdata;
                f_n     <= 4'($countones(s_axis_tkeep));
                first   <= 1'b1;
            end else begin
                crc   <= crc_beat;
                first <= 1'b0;
            end
        end
        if (rst) begin
            f_valid <= 1'b0;
            first   <= 1'b1;
        end
    end

    // ------------------------------------------------------------------ stage 2: last bytes, check
    logic [31:0] crc_part [9];
    assign crc_part[0] = f_crc;

    for (genvar n = 1; n <= 8; n++) begin : g_part
        bsp_crc32_word #(.DATA_W(8 * n)) crc_part_i (
            .crc_in(f_crc), .data(f_data[8*n-1:0]), .crc_out(crc_part[n])
        );
    end

    always_ff @(posedge clk) begin
        fcs_valid <= f_valid;
        fcs_bad   <= f_bad || crc_part[f_n] != CRC_RESIDUE;
        if (rst) fcs_valid <= 1'b0;
    end

endmodule

`default_nettype wire
