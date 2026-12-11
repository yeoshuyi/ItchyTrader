// Streams a host-built frame from template RAM when the trigger fires, overwriting a few fields on
// the way out.
//
// Templates: SLOTS slots of SLOT_WORDS 64-bit words (frame byte 8k + i in word k, bits [8i +: 8])
// in block RAM, written through tpl_wr_*, and each slot's length in bytes through len_wr_*. fire
// with fire_slot starts that slot's frame: tvalid and word 0 come the next cycle, straight from the
// block RAM's output register, and the words follow with no gap to tlast (tkeep from the length).
// On back-pressure the RAM is simply not read, so its output holds. With fire come up to STAMPS
// stamp-list entries, each stamp_en[k], stamp_off[k] (frame byte), stamp_w[k] (1..8 bytes) and
// stamp_val[k] (right-aligned, first byte most significant), overwritten as their bytes pass;
// checksums over them are the caller's (field_stamp, csum_incr). fire while busy, or for a slot of
// length 0 or longer than a slot, is not taken: rejected pulses instead. A template must not be
// written while it streams.
// Parameters : SLOTS, SLOT_WORDS (powers of 2), STAMPS (1..4)
// Latency    : 1 cycle from fire to tvalid with word 0
// Back-press.: m_axis_tready; once tvalid rises it stays high to the tlast transfer
// Resources  : SLOTS x SLOT_WORDS x 64 bits of block RAM, SLOTS x 16 bits of distributed RAM,
//              STAMPS x 90 + 40 flip-flops

`default_nettype none

module tpl_emit #(
    parameter int unsigned SLOTS      = 16,
    parameter int unsigned SLOT_WORDS = 32,
    parameter int unsigned STAMPS     = 4,
    localparam int unsigned SW        = SLOTS > 1 ? $clog2(SLOTS) : 1,
    localparam int unsigned OW        = $clog2(SLOT_WORDS),
    localparam int unsigned AW        = SW + OW
) (
    input  wire                     clk,
    input  wire                     rst,

    input  wire                     tpl_wr_en,
    input  wire  [AW-1:0]           tpl_wr_addr,   // slot * SLOT_WORDS + word
    input  wire  [63:0]             tpl_wr_data,
    input  wire                     len_wr_en,
    input  wire  [SW-1:0]           len_wr_slot,
    input  wire  [15:0]             len_wr_len,

    input  wire                     fire,
    input  wire  [SW-1:0]           fire_slot,
    input  wire  [STAMPS-1:0]       stamp_en,
    input  wire  [STAMPS-1:0][15:0] stamp_off,
    input  wire  [STAMPS-1:0][3:0]  stamp_w,
    input  wire  [STAMPS-1:0][63:0] stamp_val,
    output logic                    busy,
    output logic                    rejected,

    output logic [63:0]             m_axis_tdata,
    output logic [7:0]              m_axis_tkeep,
    output logic                    m_axis_tvalid,
    input  wire                     m_axis_tready,
    output logic                    m_axis_tlast
);

    if ((SLOTS & (SLOTS - 1)) != 0 || (SLOT_WORDS & (SLOT_WORDS - 1)) != 0 || SLOT_WORDS < 2
        || STAMPS < 1 || STAMPS > 4) begin : g_bad
        $error("tpl_emit: SLOTS and SLOT_WORDS must be powers of 2 (SLOT_WORDS >= 2), STAMPS 1..4");
    end

    // ------------------------------------------------------------------ templates
    logic [15:0] lens [SLOTS];
    always_ff @(posedge clk) begin
        if (len_wr_en) lens[len_wr_slot] <= len_wr_len;
    end

    logic          rd_en;
    logic [AW-1:0] rd_addr;
    logic [63:0]   rd_data;
    ram_dp #(.W(64), .DEPTH(SLOTS * SLOT_WORDS), .BLOCK(1'b1)) ram_i (
        .wr_clk(clk), .wr_en(tpl_wr_en), .wr_addr(tpl_wr_addr), .wr_data(tpl_wr_data),
        .rd_clk(clk), .rd_en(rd_en), .rd_addr(rd_addr), .rd_data(rd_data)
    );

    // ------------------------------------------------------------------ the frame
    logic [SW-1:0]           slot_q;
    logic [OW-1:0]           idx;       // the word on the bus
    logic [OW-1:0]           last_idx;
    logic [7:0]              last_keep;
    logic [STAMPS-1:0]       en_q;
    logic [STAMPS-1:0][15:0] off_q;
    logic [STAMPS-1:0][3:0]  w_q;
    logic [STAMPS-1:0][63:0] val_q;

    wire [15:0] len    = lens[fire_slot];
    wire        len_ok = len != 16'd0 && len <= 16'(SLOT_WORDS * 8);
    wire        start  = fire && !busy && len_ok;
    wire        last   = idx == last_idx;
    wire        take   = m_axis_tvalid && m_axis_tready;

    assign rd_en   = start || take;  // after the last word, a spare read nobody sees
    assign rd_addr = start ? {fire_slot, OW'(0)} : {slot_q, idx + OW'(1)};

    always_ff @(posedge clk) begin
        rejected <= fire && !start;
        if (start) begin
            busy      <= 1'b1;
            slot_q    <= fire_slot;
            idx       <= '0;
            last_idx  <= OW'((len - 16'd1) >> 3);
            last_keep <= 8'((9'd1 << (len[2:0] == 3'd0 ? 4'd8 : {1'b0, len[2:0]})) - 9'd1);
            en_q      <= stamp_en;
            off_q     <= stamp_off;
            w_q       <= stamp_w;
            val_q     <= stamp_val;
        end else if (take) begin
            if (last) busy <= 1'b0;
            else      idx  <= idx + OW'(1);
        end
        if (rst) begin
            busy     <= 1'b0;
            rejected <= 1'b0;
        end
    end

    // ------------------------------------------------------------------ out, with the stamps
    always_comb begin
        logic [15:0] o;
        logic [15:0] k;
        m_axis_tvalid = busy;
        m_axis_tlast  = last;
        m_axis_tkeep  = last ? last_keep : 8'hFF;
        m_axis_tdata  = rd_data;
        o = '0;
        k = '0;
        for (int unsigned j = 0; j < 8; j++) begin
            o = 16'({idx, 3'b000}) + 16'(j);
            for (int unsigned s = 0; s < STAMPS; s++) begin
                k = o - off_q[s];
                if (en_q[s] && o >= off_q[s] && k < 16'(w_q[s])) begin
                    m_axis_tdata[8*j +: 8] = val_q[s][8*(w_q[s]-4'd1-k[3:0]) +: 8];
                end
            end
        end
    end

endmodule

`default_nettype wire
