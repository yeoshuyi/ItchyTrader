// AXI4 slave to a 32-bit AXI4-Lite master, one lane at a time: puts a DMA engine (the XDMA's
// memory-mapped master) in front of a register and ring map that speaks AXI4-Lite.
//
// One burst at a time; when a read and a write wait together they take turns. Each beat is split
// into its 32-bit lanes, issued in ascending address order, so a ring word wider than 32 bits lands
// when its top lane is written (axil_ring_port). A write lane whose strobes are all zero is skipped.
// INCR bursts of full-width beats only, which is what the XDMA issues: the burst type and size are
// not checked, and the address is aligned down to a beat. A write burst answers the worst response
// of its lanes, and each read beat the worst of its own. Reads fetch every lane of a beat, since
// AXI4 has no read strobes, so a read of a beat that holds an unmapped address answers an error.
// Parameters : DATA_W (32 x a power of 2), ADDR_W, ID_W, AXIL_ADDR_W (address bits passed on)
// Latency    : one AXI4-Lite transaction per lane, plus a cycle per beat and per burst
// Back-press.: W is taken a beat at a time once its lanes are done; R waits for its lanes
// Resources  : about DATA_W + DATA_W / 8 + AXIL_ADDR_W + 20 flip-flops

`default_nettype none

module axi_to_axil #(
    parameter int unsigned DATA_W      = 256,
    parameter int unsigned ADDR_W      = 64,
    parameter int unsigned ID_W        = 4,
    parameter int unsigned AXIL_ADDR_W = 32
) (
    input  wire                     clk,
    input  wire                     rst,

    input  wire  [ID_W-1:0]         s_axi_awid,
    input  wire  [ADDR_W-1:0]       s_axi_awaddr,
    input  wire  [7:0]              s_axi_awlen,
    input  wire  [2:0]              s_axi_awsize,
    input  wire  [1:0]              s_axi_awburst,
    input  wire                     s_axi_awvalid,
    output logic                    s_axi_awready,
    input  wire  [DATA_W-1:0]       s_axi_wdata,
    input  wire  [DATA_W/8-1:0]     s_axi_wstrb,
    input  wire                     s_axi_wlast,
    input  wire                     s_axi_wvalid,
    output logic                    s_axi_wready,
    output logic [ID_W-1:0]         s_axi_bid,
    output logic [1:0]              s_axi_bresp,
    output logic                    s_axi_bvalid,
    input  wire                     s_axi_bready,
    input  wire  [ID_W-1:0]         s_axi_arid,
    input  wire  [ADDR_W-1:0]       s_axi_araddr,
    input  wire  [7:0]              s_axi_arlen,
    input  wire  [2:0]              s_axi_arsize,
    input  wire  [1:0]              s_axi_arburst,
    input  wire                     s_axi_arvalid,
    output logic                    s_axi_arready,
    output logic [ID_W-1:0]         s_axi_rid,
    output logic [DATA_W-1:0]       s_axi_rdata,
    output logic [1:0]              s_axi_rresp,
    output logic                    s_axi_rlast,
    output logic                    s_axi_rvalid,
    input  wire                     s_axi_rready,

    output logic [AXIL_ADDR_W-1:0]  m_axil_awaddr,
    output logic                    m_axil_awvalid,
    input  wire                     m_axil_awready,
    output logic [31:0]             m_axil_wdata,
    output logic [3:0]              m_axil_wstrb,
    output logic                    m_axil_wvalid,
    input  wire                     m_axil_wready,
    input  wire  [1:0]              m_axil_bresp,
    input  wire                     m_axil_bvalid,
    output logic                    m_axil_bready,
    output logic [AXIL_ADDR_W-1:0]  m_axil_araddr,
    output logic                    m_axil_arvalid,
    input  wire                     m_axil_arready,
    input  wire  [31:0]             m_axil_rdata,
    input  wire  [1:0]              m_axil_rresp,
    input  wire                     m_axil_rvalid,
    output logic                    m_axil_rready
);

    localparam int unsigned LANES      = DATA_W / 32;
    localparam int unsigned LW         = LANES > 1 ? $clog2(LANES) : 1;
    localparam int unsigned BEAT_BYTES = DATA_W / 8;
    localparam int unsigned BEAT_LSB   = $clog2(BEAT_BYTES);

    if (DATA_W % 32 != 0 || (LANES & (LANES - 1)) != 0) begin : g_bad_width
        $error("axi_to_axil: DATA_W must be 32 x a power of 2");
    end
    if (AXIL_ADDR_W > ADDR_W || AXIL_ADDR_W <= BEAT_LSB) begin : g_bad_addr
        $error("axi_to_axil: AXIL_ADDR_W must fit ADDR_W and hold a beat offset");
    end

    typedef enum logic [2:0] {
        S_IDLE, S_W_BEAT, S_W_LANE, S_W_RESP, S_B, S_R_LANE, S_R_WAIT, S_R
    } state_t;

    state_t                  state;
    logic                    prefer_read;  // whose turn it is when both wait
    logic [ID_W-1:0]         id_q;
    logic [AXIL_ADDR_W-1:0]  beat_addr;    // aligned to a beat
    logic [7:0]              beats_left;   // read beats after this one
    logic [DATA_W-1:0]       data_q;
    logic [DATA_W/8-1:0]     strb_q;
    logic                    last_q;
    logic [LW-1:0]           lane;
    logic [1:0]              resp_q;       // worst response so far
    logic                    aw_sent, w_sent;

    wire take_write = s_axi_awvalid && (!s_axi_arvalid || !prefer_read);
    wire take_read  = s_axi_arvalid && (!s_axi_awvalid || prefer_read);
    wire last_lane  = lane == LW'(LANES - 1);
    wire [LW-1:0] next_lane = last_lane ? '0 : lane + 1'b1;
    wire [3:0] lane_strb = strb_q[4*lane +: 4];
    wire [AXIL_ADDR_W-1:0] lane_addr = beat_addr | (AXIL_ADDR_W'(lane) << 2);

    function automatic logic [1:0] worst(input logic [1:0] a, input logic [1:0] b);
        return a > b ? a : b;
    endfunction

    always_comb begin
        s_axi_awready  = state == S_IDLE && take_write;
        s_axi_arready  = state == S_IDLE && take_read;
        s_axi_wready   = state == S_W_BEAT;
        s_axi_bvalid   = state == S_B;
        s_axi_bid      = id_q;
        s_axi_bresp    = resp_q;
        s_axi_rvalid   = state == S_R;
        s_axi_rid      = id_q;
        s_axi_rdata    = data_q;
        s_axi_rresp    = resp_q;
        s_axi_rlast    = beats_left == 8'd0;

        m_axil_awaddr  = lane_addr;
        m_axil_awvalid = state == S_W_LANE && lane_strb != 4'd0 && !aw_sent;
        m_axil_wdata   = data_q[32*lane +: 32];
        m_axil_wstrb   = lane_strb;
        m_axil_wvalid  = state == S_W_LANE && lane_strb != 4'd0 && !w_sent;
        m_axil_bready  = state == S_W_RESP;
        m_axil_araddr  = lane_addr;
        m_axil_arvalid = state == S_R_LANE;
        m_axil_rready  = state == S_R_WAIT;
    end

    always_ff @(posedge clk) begin
        unique case (state)
            S_IDLE: begin
                resp_q <= 2'b00;
                lane   <= '0;
                if (s_axi_awready) begin
                    id_q        <= s_axi_awid;
                    beat_addr   <= {s_axi_awaddr[AXIL_ADDR_W-1:BEAT_LSB], BEAT_LSB'(0)};
                    prefer_read <= 1'b1;
                    state       <= S_W_BEAT;
                end else if (s_axi_arready) begin
                    id_q        <= s_axi_arid;
                    beat_addr   <= {s_axi_araddr[AXIL_ADDR_W-1:BEAT_LSB], BEAT_LSB'(0)};
                    beats_left  <= s_axi_arlen;
                    prefer_read <= 1'b0;
                    state       <= S_R_LANE;
                end
            end
            S_W_BEAT: if (s_axi_wvalid) begin
                data_q <= s_axi_wdata;
                strb_q <= s_axi_wstrb;
                last_q <= s_axi_wlast;
                lane   <= '0;
                state  <= S_W_LANE;
            end
            S_W_LANE: begin
                if (lane_strb == 4'd0) begin
                    lane <= next_lane;
                    if (last_lane) begin
                        beat_addr <= beat_addr + AXIL_ADDR_W'(BEAT_BYTES);
                        state     <= last_q ? S_B : S_W_BEAT;
                    end
                end else begin
                    if (m_axil_awvalid && m_axil_awready) aw_sent <= 1'b1;
                    if (m_axil_wvalid && m_axil_wready)   w_sent  <= 1'b1;
                    if ((aw_sent || m_axil_awready) && (w_sent || m_axil_wready)) state <= S_W_RESP;
                end
            end
            S_W_RESP: if (m_axil_bvalid) begin
                resp_q  <= worst(resp_q, m_axil_bresp);
                aw_sent <= 1'b0;
                w_sent  <= 1'b0;
                lane    <= next_lane;
                if (last_lane) begin
                    beat_addr <= beat_addr + AXIL_ADDR_W'(BEAT_BYTES);
                    state     <= last_q ? S_B : S_W_BEAT;
                end else begin
                    state <= S_W_LANE;
                end
            end
            S_B: if (s_axi_bready) state <= S_IDLE;
            S_R_LANE: if (m_axil_arready) state <= S_R_WAIT;
            S_R_WAIT: if (m_axil_rvalid) begin
                data_q[32*lane +: 32] <= m_axil_rdata;
                resp_q                <= worst(resp_q, m_axil_rresp);
                lane                  <= next_lane;
                state                 <= last_lane ? S_R : S_R_LANE;
            end
            S_R: if (s_axi_rready) begin
                resp_q <= 2'b00;
                if (beats_left == 8'd0) begin
                    state <= S_IDLE;
                end else begin
                    beats_left <= beats_left - 1'b1;
                    beat_addr  <= beat_addr + AXIL_ADDR_W'(BEAT_BYTES);
                    state      <= S_R_LANE;
                end
            end
            default: state <= S_IDLE;
        endcase
        if (rst) begin
            state       <= S_IDLE;
            prefer_read <= 1'b0;
            aw_sent     <= 1'b0;
            w_sent      <= 1'b0;
        end
    end

    // Address bits above AXIL_ADDR_W and below a beat, the write length (wlast ends a burst), and
    // the burst type and size (INCR, full width) are not used.
    wire unused_ok = &{1'b0, s_axi_awaddr, s_axi_araddr, s_axi_awlen, s_axi_awsize, s_axi_awburst,
                       s_axi_arsize, s_axi_arburst, 1'b0};

endmodule

`default_nettype wire
