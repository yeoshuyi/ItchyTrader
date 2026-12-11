// Writes records into a ring of fixed-size slots in RAM, for a reader on the other side (the host).
//
// A record is a run of words ending with in_last; it goes into slot head % SLOTS, word k at
// address slot * SLOT_WORDS + k. With HDR_W > 0, in_hdr (valid with in_last) goes to the slot's
// entry in a separate header RAM. head counts the records written and advances only when a record
// is complete, so a reader that follows head never sees part of one; tail counts the records the
// reader has finished with. Both wrap at 2 x SLOTS, so full (SLOTS ahead) and empty differ.
// Never back-pressures: a record that starts while every slot is full is dropped whole (drops),
// and so is one longer than a slot (oversize). frame_rst drops a record in progress and keeps head and the
// counters (a reset of the source alone); rst clears everything.
// Parameters : W (bits per word), SLOTS (power of 2), SLOT_WORDS (power of 2), HDR_W (0: none)
// Latency    : a record's words reach the RAM in the cycle they arrive; head advances with its last
// Back-press.: none
// Resources  : about 2 x log2(SLOTS x SLOT_WORDS) + 70 flip-flops; the RAMs are outside

`default_nettype none

module ring_writer #(
    parameter int unsigned W          = 64,
    parameter int unsigned SLOTS      = 64,
    parameter int unsigned SLOT_WORDS = 256,
    parameter int unsigned HDR_W      = 0,
    localparam int unsigned IW        = $clog2(SLOTS),
    localparam int unsigned OW        = SLOT_WORDS > 1 ? $clog2(SLOT_WORDS) : 1,
    localparam int unsigned AW        = IW + (SLOT_WORDS > 1 ? OW : 0),
    localparam int unsigned HW        = HDR_W > 0 ? HDR_W : 1
) (
    input  wire                        clk,
    input  wire                        rst,
    input  wire                        frame_rst,

    input  wire                        in_valid,
    input  wire  [W-1:0]               in_data,
    input  wire                        in_last,
    input  wire  [HW-1:0]              in_hdr,

    input  wire  [IW:0]                tail,
    output logic [IW:0]                head,

    output logic                       ram_we,
    output logic [AW-1:0]              ram_addr,
    output logic [W-1:0]               ram_data,
    output logic                       hdr_we,
    output logic [IW-1:0]              hdr_addr,
    output logic [HW-1:0]              hdr_data,

    output logic [31:0]                drops,
    output logic [31:0]                oversize
);

    if ((SLOTS & (SLOTS - 1)) != 0 || (SLOT_WORDS & (SLOT_WORDS - 1)) != 0) begin : g_bad
        $error("ring_writer: SLOTS and SLOT_WORDS must be powers of 2");
    end

    logic          in_rec, keep;
    logic [OW:0]   word;       // words of this record so far (up to SLOT_WORDS)

    wire [IW-1:0]  slot  = head[IW-1:0];
    wire           full  = (head - tail) == (IW + 1)'(SLOTS);
    wire           first = !in_rec;
    // A record is kept from its first word if a slot is free, and while it fits.
    wire           keep_now = (first ? !full : keep) && (first || word < (OW + 1)'(SLOT_WORDS));
    wire [OW:0]    index    = first ? '0 : word;

    assign ram_we   = in_valid && keep_now;
    assign ram_addr = SLOT_WORDS > 1 ? AW'({slot, index[OW-1:0]}) : AW'(slot);
    assign ram_data = in_data;
    assign hdr_we   = HDR_W > 0 && in_valid && in_last && keep_now;
    assign hdr_addr = slot;
    assign hdr_data = in_hdr;

    always_ff @(posedge clk) begin
        if (in_valid && !frame_rst) begin
            in_rec <= !in_last;
            keep   <= keep_now;
            word   <= index + 1'b1;
            if (first && full) drops <= drops + 32'd1;
            if (!first && keep && !keep_now) oversize <= oversize + 32'd1;
            if (in_last && keep_now) head <= head + 1'b1;
        end
        if (frame_rst) begin
            in_rec <= 1'b0;
            keep   <= 1'b0;
        end
        if (rst) begin
            in_rec   <= 1'b0;
            keep     <= 1'b0;
            head     <= '0;
            drops    <= '0;
            oversize <= '0;
        end
    end

endmodule

`default_nettype wire
