// Resets the host rings' indices in both clock domains together, so that no index ever jumps on
// one side alone: a host reset also resets the line side's indices, and the host side stays in
// reset until the line side has reset and released.
//
// A four-phase handshake through two bsp_sync_bit synchronisers. host_rst raises req; the line
// side holds line_ring_rst from seeing req until its acknowledgement has gone round and fallen
// again, and host_ring_rst covers that whole time. A host reset during a handshake extends
// host_ring_rst to its end. The indices are therefore zero on both sides,
// and the Gray-coded crossings between them have settled, before either side uses them. If the
// line clock is stopped, host_ring_rst waits for it. A reset of the line side alone does not
// reset the rings (the frame state takes that, see ring_writer and ring_reader).
// Parameters : none
// Latency    : host_ring_rst ends about 3 line + 5 host cycles after host_rst
// Back-press.: n/a
// Resources  : 4 synchroniser flip-flops, 4 flip-flops
// Constraints: the req and ack synchronisers carry ASYNC_REG (bsp_sync_bit)

`default_nettype none

module ring_reset_bridge (
    input  wire  host_clk,
    input  wire  host_rst,
    output logic host_ring_rst,

    input  wire  line_clk,
    output logic line_ring_rst
);

    // Power-up values hold both sides in reset until the first handshake completes.
    logic req = 1'b1, req_s, ack = 1'b0, ack_s;
    logic host_q = 1'b1, line_q = 1'b1;

    bsp_sync_bit #(.INIT(1'b1)) req_sync_i (.clk(line_clk), .d(req), .q(req_s));
    bsp_sync_bit #(.INIT(1'b0)) ack_sync_i (.clk(host_clk), .d(ack), .q(ack_s));

    // A host reset while the handshake is winding down (req low, ack not yet fallen) raises no new
    // request: a short one could reach the line side after the host side has released. The host
    // side's indices have been held at zero since before the line side's reset, so the indices
    // still agree when it releases.
    wire winding_down = host_q && !req;
    always_ff @(posedge host_clk) begin
        if (host_rst && !winding_down) req <= 1'b1;
        else if (ack_s)                req <= 1'b0;
        if (host_rst)                  host_q <= 1'b1;
        else if (!req && !ack_s)       host_q <= 1'b0;
    end
    assign host_ring_rst = host_q;

    always_ff @(posedge line_clk) begin
        ack    <= req_s;
        line_q <= req_s || ack;
    end
    assign line_ring_rst = line_q;

endmodule

`default_nettype wire
