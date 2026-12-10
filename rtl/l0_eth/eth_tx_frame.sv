// Transmit framing: AXI4-Stream frames (no FCS) straight to unscrambled 66-bit blocks.
//
// The block output is combinational from the current beat and this module's state; the scrambler
// behind it holds the path's only data register, so a beat's bytes leave that register one cycle
// after the beat. Adds the preamble (start block, lane 0), pads frames to 60 bytes, appends the FCS
// and keeps at least 12 bytes of inter-frame gap.
//   s_axis_tstart: start a frame now even though beat 0 is not ready yet; the start block goes out
//                  this cycle and beat 0 must be valid on the next one. Without it the start block
//                  goes out when tvalid is first seen, with tready low, and beat 0 follows. Only
//                  taken when start_ready and en are high; hold it until started pulses.
//   tuser on the last beat sends the frame with an inverted (bad) FCS.
//   A tvalid gap inside a frame sends an error block and drops the rest of the frame up to tlast.
// The FCS of a partial last beat is computed and placed in the same cycle (no end-of-frame stage),
// which is the deepest path here: CRC over 1..8 bytes, then placement, then the scrambler.
// tkeep must be all ones except on the last beat, where it is contiguous from bit 0.
// Parameters : none
// Latency    : 0 cycles to the block output (1 to the scrambler's register)
// Back-press.: tready, low in the start cycle, while padding, in the FCS tail cycle and the gap, and
//              whenever en is low
// Resources  : about 80 flip-flops, ten CRC XOR networks

`default_nettype none

module eth_tx_frame (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,

    input  wire  [63:0] s_axis_tdata,
    input  wire  [7:0]  s_axis_tkeep,
    input  wire         s_axis_tvalid,
    output logic        s_axis_tready,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tuser,
    input  wire         s_axis_tstart,
    output logic        start_ready,
    output logic        started,

    output logic [1:0]  blk_header,
    output logic [63:0] blk_payload,
    output logic        aborted
);

    localparam logic [1:0]  SYNC_DATA   = 2'b10;
    localparam logic [1:0]  SYNC_CTRL   = 2'b01;
    localparam logic [63:0] IDLE_BLOCK  = 64'h1E;
    localparam logic [63:0] START_BLOCK = 64'hD555_5555_5555_5578;
    localparam logic [31:0] CRC_INIT    = 32'hFFFF_FFFF;
    localparam int unsigned MIN_BYTES   = 60;

    function automatic logic [63:0] error_block();
        logic [63:0] b;
        b = 64'h1E;
        for (int i = 0; i < 8; i++) b[8 + 7*i +: 7] = 7'h1E;
        return b;
    endfunction

    function automatic logic [7:0] term_type(input logic [2:0] k);
        unique case (k)
            3'd0: return 8'h87;
            3'd1: return 8'h99;
            3'd2: return 8'hAA;
            3'd3: return 8'hB4;
            3'd4: return 8'hCC;
            3'd5: return 8'hD2;
            3'd6: return 8'hE1;
            default: return 8'hFF;
        endcase
    endfunction

    // A terminate block carrying k data bytes (lanes 0..k-1) and idle lanes after the terminate.
    function automatic logic [63:0] term_block(input logic [2:0] k, input logic [55:0] data);
        logic [63:0] b;
        b = {data, term_type(k)};
        for (int i = 0; i < 7; i++) if (i >= int'(k)) b[8 + 8*i +: 8] = 8'h00;
        return b;
    endfunction

    // Idle blocks owed after a terminate block with k data bytes: /T/ plus idles >= 12 bytes.
    function automatic logic [1:0] gap_blocks(input logic [2:0] k);
        return k <= 3'd4 ? 2'd1 : 2'd2;
    endfunction

    typedef enum logic [2:0] {S_IDLE, S_DATA, S_PAD, S_TAIL, S_DROP} state_t;

    state_t      state;
    logic [31:0] crc;         // CRC register over the bytes sent so far
    logic [6:0]  nbytes;      // bytes sent so far (multiple of 8), saturating at 64
    logic [1:0]  gap;         // idle blocks still owed before the next start
    logic        bad;         // poison for a padded frame, applied at its FCS
    logic [31:0] tail_fcs;    // FCS bytes still to send in the tail terminate block
    logic [2:0]  tail_k;

    // ------------------------------------------------------------------ CRC networks
    logic [3:0]  n;           // bytes in this beat
    logic [63:0] keepmask, data;
    always_comb begin
        n = 4'($countones(s_axis_tkeep));
        for (int i = 0; i < 8; i++) keepmask[8*i +: 8] = {8{s_axis_tkeep[i]}};
        data = state == S_PAD ? 64'd0 : s_axis_tdata & keepmask;   // padding is zero bytes
    end

    logic [31:0] crc_beat;
    logic [31:0] crc_part [9];
    logic [31:0] crc_zero4;
    assign crc_part[0] = crc;

    bsp_crc32_word #(.DATA_W(64)) crc_beat_i (.crc_in(crc), .data(data), .crc_out(crc_beat));
    bsp_crc32_word #(.DATA_W(32)) crc_zero4_i (.crc_in(crc), .data(32'd0), .crc_out(crc_zero4));
    for (genvar k = 1; k <= 8; k++) begin : g_part
        bsp_crc32_word #(.DATA_W(8 * k)) crc_part_i (
            .crc_in(crc), .data(data[8*k-1:0]), .crc_out(crc_part[k])
        );
    end

    // FCS of this beat if it is the last: complement of the CRC, inverted again to poison.
    wire [31:0] fcs_last = ~crc_part[n] ^ {32{s_axis_tuser}};
    wire [6:0]  total    = nbytes + 7'(n);

    // ------------------------------------------------------------------ block assembly
    logic       take_start, take_beat, gap_in_frame;
    always_comb begin
        blk_header    = SYNC_CTRL;
        blk_payload   = IDLE_BLOCK;
        s_axis_tready = 1'b0;
        start_ready   = state == S_IDLE && gap == '0;
        take_start    = 1'b0;
        take_beat     = 1'b0;
        gap_in_frame  = 1'b0;
        unique case (state)
            S_IDLE: begin
                if (start_ready && (s_axis_tstart || s_axis_tvalid)) begin
                    blk_payload = START_BLOCK;
                    take_start  = 1'b1;
                end
            end
            S_DATA: begin
                s_axis_tready = en;
                if (!s_axis_tvalid) begin
                    blk_payload  = error_block();
                    gap_in_frame = 1'b1;
                end else begin
                    take_beat  = 1'b1;
                    blk_header = SYNC_DATA;
                    if (!s_axis_tlast || total < 7'(MIN_BYTES)) begin
                        if (nbytes == 7'd56 && s_axis_tlast) begin
                            // Short frame ending in bytes 56..63: pad to 60, FCS in lanes 4..7.
                            blk_payload = {~crc_part[4] ^ {32{s_axis_tuser}}, data[31:0]};
                        end else begin
                            blk_payload = data;
                        end
                    end else if (n == 4'd8) begin
                        blk_payload = data;
                    end else if (n >= 4'd4) begin
                        blk_payload = data | (64'(fcs_last) << (8 * n));
                    end else begin
                        blk_header  = SYNC_CTRL;
                        blk_payload = term_block(3'(n + 4'd4), 56'({fcs_last, 24'd0} >> (8 * (3 - n))) | 56'(data));
                    end
                end
            end
            S_PAD: begin
                blk_header  = SYNC_DATA;
                blk_payload = nbytes == 7'd56 ? {~crc_zero4 ^ {32{bad}}, 32'd0} : 64'd0;
            end
            S_TAIL: begin
                blk_payload = term_block(tail_k, 56'(tail_fcs));
            end
            default: begin   // S_DROP
                s_axis_tready = en;
            end
        endcase
    end

    assign aborted = en && gap_in_frame;
    assign started = en && take_start;

    // ------------------------------------------------------------------ state
    always_ff @(posedge clk) begin
        if (en) begin
            unique case (state)
                S_IDLE: begin
                    if (gap != '0) gap <= gap - 1'b1;
                    if (take_start) begin
                        state  <= S_DATA;
                        crc    <= CRC_INIT;
                        nbytes <= '0;
                    end
                end
                S_DATA: begin
                    if (gap_in_frame) begin
                        state <= S_DROP;
                    end else if (take_beat) begin
                        crc    <= crc_beat;
                        nbytes <= nbytes >= 7'd64 ? nbytes : nbytes + 7'd8;
                        if (s_axis_tlast) begin
                            if (total < 7'(MIN_BYTES)) begin
                                if (nbytes == 7'd56) begin
                                    state    <= S_TAIL;
                                    tail_k   <= 3'd0;
                                end else begin
                                    state <= S_PAD;
                                    bad   <= s_axis_tuser;
                                end
                            end else if (n == 4'd8) begin
                                state    <= S_TAIL;
                                tail_k   <= 3'd4;
                                tail_fcs <= ~crc_beat ^ {32{s_axis_tuser}};
                            end else if (n >= 4'd4) begin
                                state    <= S_TAIL;
                                tail_k   <= 3'(n - 4'd4);
                                tail_fcs <= fcs_last >> (8 * (8 - n));
                            end else begin
                                state <= S_IDLE;
                                gap   <= gap_blocks(3'(n + 4'd4));
                            end
                        end
                    end
                end
                S_PAD: begin
                    crc    <= crc_beat;
                    nbytes <= nbytes + 7'd8;
                    if (nbytes == 7'd56) begin
                        state  <= S_TAIL;
                        tail_k <= 3'd0;
                    end
                end
                S_TAIL: begin
                    state <= S_IDLE;
                    gap   <= gap_blocks(tail_k);
                end
                default: begin   // S_DROP
                    if (s_axis_tvalid && s_axis_tlast) begin
                        state <= S_IDLE;
                        gap   <= 2'd1;
                    end
                end
            endcase
        end
        if (rst) begin
            state <= S_IDLE;
            gap   <= '0;
        end
    end

endmodule

`default_nettype wire
