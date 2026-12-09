// One SFP cage's link test on the low-latency MAC/PCS: generator -> MAC/PCS -> FCS strip -> checker.
//
// The BSP's test-frame generator sends numbered broadcast frames; the checker counts frames that
// arrive intact and in sequence. Everything after the receive clock crossing runs in clk, so the
// counters are in clk too.
// inj_sel sends the inject stream (for example pkt_inject) instead of the generator's frames;
// change it only while both sources are idle. tx_started and rx_sof mark each frame's start
// block leaving the MAC and arriving out of the receive clock crossing, for latency probes.
// Parameters : SRC_MAC (generator source address), SYNC_STAGES (receive clock crossing)
// Latency    : not on a latency path
// Back-press.: none
// Resources  : the MAC/PCS plus about 300 flip-flops

`default_nettype none

module eth_ll_test_port #(
    parameter logic [47:0] SRC_MAC     = 48'h02_00_00_00_00_00,
    parameter int unsigned SYNC_STAGES = 2
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         rx_clk,
    input  wire         rx_rst,
    input  wire  [63:0] serdes_rx_data,
    output logic [63:0] serdes_tx_data,

    input  wire         gen_enable,
    input  wire  [13:0] gen_len,

    input  wire         inj_sel,
    input  wire  [63:0] inj_tdata,
    input  wire  [7:0]  inj_tkeep,
    input  wire         inj_tvalid,
    input  wire         inj_tlast,
    input  wire         inj_tuser,
    output logic        inj_tready,
    output logic        tx_started,
    output logic        rx_sof,

    output logic        block_lock,
    output logic        cdc_overflow,
    output logic [31:0] tx_frames,
    output logic [31:0] rx_ok,
    output logic [31:0] rx_bad,
    output logic [31:0] rx_seq_err
);

    logic [63:0] gen_tdata, tx_tdata, rx_tdata, chk_tdata;
    logic [7:0]  gen_tkeep, tx_tkeep, rx_tkeep, chk_tkeep;
    logic        gen_tvalid, gen_tready, gen_tlast, gen_tuser;
    logic        tx_tvalid, tx_tready, tx_tlast, tx_tuser;
    logic        rx_tvalid, rx_tlast, rx_tuser, chk_tvalid, chk_tlast, chk_tuser;
    logic        fcs_valid, fcs_bad;

    bsp_eth_pkt_gen #(.DATA_W(64), .SRC_MAC(SRC_MAC)) gen_i (
        .clk(clk), .rst(rst), .enable(gen_enable), .frame_len(gen_len),
        .m_axis_tdata(gen_tdata), .m_axis_tkeep(gen_tkeep), .m_axis_tvalid(gen_tvalid),
        .m_axis_tready(gen_tready), .m_axis_tlast(gen_tlast), .m_axis_tuser(gen_tuser),
        .frame_count(tx_frames)
    );

    assign tx_tdata   = inj_sel ? inj_tdata  : gen_tdata;
    assign tx_tkeep   = inj_sel ? inj_tkeep  : gen_tkeep;
    assign tx_tvalid  = inj_sel ? inj_tvalid : gen_tvalid;
    assign tx_tlast   = inj_sel ? inj_tlast  : gen_tlast;
    assign tx_tuser   = inj_sel ? inj_tuser  : gen_tuser;
    assign gen_tready = !inj_sel && tx_tready;
    assign inj_tready = inj_sel && tx_tready;

    eth_mac_pcs_ll #(.SYNC_STAGES(SYNC_STAGES)) mac_i (
        .clk(clk), .rst(rst), .rx_clk(rx_clk), .rx_rst(rx_rst),
        .serdes_rx_data(serdes_rx_data), .serdes_tx_data(serdes_tx_data),
        .block_lock(block_lock), .cdc_overflow(cdc_overflow), .sof(rx_sof), .bad_block(),
        .early_valid(), .early_bytes(), .early_prev(), .early_blk(), .early_shift(),
        .early_last(), .early_n(),
        .m_axis_rx_tdata(rx_tdata), .m_axis_rx_tkeep(rx_tkeep), .m_axis_rx_tvalid(rx_tvalid),
        .m_axis_rx_tlast(rx_tlast), .m_axis_rx_tuser(rx_tuser),
        .fcs_valid(fcs_valid), .fcs_bad(fcs_bad),
        .s_axis_tx_tdata(tx_tdata), .s_axis_tx_tkeep(tx_tkeep), .s_axis_tx_tvalid(tx_tvalid),
        .s_axis_tx_tready(tx_tready), .s_axis_tx_tlast(tx_tlast), .s_axis_tx_tuser(tx_tuser),
        .s_axis_tx_tstart(1'b0), .tx_start_ready(), .tx_started(tx_started), .tx_aborted()
    );

    eth_rx_strip_fcs strip_i (
        .clk(clk), .rst(rst),
        .s_axis_tdata(rx_tdata), .s_axis_tkeep(rx_tkeep), .s_axis_tvalid(rx_tvalid),
        .s_axis_tlast(rx_tlast), .s_axis_tuser(rx_tuser), .fcs_valid(fcs_valid), .fcs_bad(fcs_bad),
        .m_axis_tdata(chk_tdata), .m_axis_tkeep(chk_tkeep), .m_axis_tvalid(chk_tvalid),
        .m_axis_tlast(chk_tlast), .m_axis_tuser(chk_tuser)
    );

    bsp_eth_pkt_check #(.DATA_W(64)) check_i (
        .clk(clk), .rst(rst),
        .s_axis_tdata(chk_tdata), .s_axis_tkeep(chk_tkeep), .s_axis_tvalid(chk_tvalid),
        .s_axis_tlast(chk_tlast), .s_axis_tuser(chk_tuser),
        .frames_ok(rx_ok), .frames_bad(rx_bad), .seq_errors(rx_seq_err)
    );

endmodule

`default_nettype wire
