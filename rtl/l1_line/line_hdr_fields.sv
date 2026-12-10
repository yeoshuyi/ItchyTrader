// Captures the classifier's header fields from an Ethernet frame as its first five beats arrive.
//
// Byte i of the frame is in beat i / 8, bits [8(i % 8) + 7 : 8(i % 8)]. Fields (untagged Ethernet
// II): destination MAC bytes 0-5, ethertype 12-13; for IPv4 (ethertype 0x0800, version 4) the
// protocol at 23 and the destination IP at 30-33; with no IP options and no fragment offset, the
// UDP or TCP destination port at 36-37. A frame that ends before byte 33 has no IPv4 fields, and
// one that ends before byte 37 no port.
// done pulses once per frame, after the beat holding byte 37 or after a shorter frame's last beat;
// the fields stay valid until the next frame's done.
// Parameters : none
// Latency    : done and the fields 1 cycle after the beat holding byte 37, or 2 cycles after
//              the last beat of a shorter frame
// Back-press.: none (no tready: beats are taken whenever tvalid is high)
// Resources  : about 150 flip-flops

`default_nettype none

module line_hdr_fields
    import line_pkg::*;
(
    input  wire         clk,
    input  wire         rst,
    input  wire  [63:0] tdata,
    input  wire  [7:0]  tkeep,
    input  wire         tvalid,
    input  wire         tlast,

    output hdr_fields_t fields,
    output logic        is_ipv4,
    output logic        has_port,
    output logic        done
);

    localparam logic [15:0] ETHERTYPE_IPV4 = 16'h0800;
    localparam logic [7:0]  PROTO_TCP = 8'd6, PROTO_UDP = 8'd17;

    function automatic logic [7:0] lane(input logic [63:0] d, input int unsigned i);
        return d[8*i +: 8];
    endfunction

    logic [2:0]  beat;          // beat number within the frame, saturating at 5
    logic        short_end;     // the frame ended before its IPv4 fields
    logic [47:0] dst_mac;
    logic [15:0] ethertype, dst_ip_high;
    logic [7:0]  ver_ihl, ip_proto;
    logic [12:0] frag_offset;

    wire ipv4_frame = ethertype == ETHERTYPE_IPV4 && ver_ihl[7:4] == 4'd4;

    always_ff @(posedge clk) begin
        done      <= short_end;
        short_end <= 1'b0;
        if (short_end) begin
            fields   <= '{dst_mac: dst_mac, ethertype: ethertype, default: '0};
            is_ipv4  <= 1'b0;
            has_port <= 1'b0;
        end
        if (tvalid) begin
            if (beat != 3'd5) beat <= beat + 1'b1;
            case (beat)
                3'd0: begin
                    dst_mac     <= {lane(tdata, 0), lane(tdata, 1), lane(tdata, 2),
                                    lane(tdata, 3), lane(tdata, 4), lane(tdata, 5)};
                    ethertype   <= '0;
                    ver_ihl     <= '0;
                end
                3'd1: begin
                    ethertype   <= {lane(tdata, 4), lane(tdata, 5)};
                    ver_ihl     <= lane(tdata, 6);
                end
                3'd2: begin
                    frag_offset <= {tdata[32 +: 5], lane(tdata, 5)};  // byte 20, low 5 bits
                    ip_proto    <= lane(tdata, 7);
                end
                3'd3: dst_ip_high <= {lane(tdata, 6), lane(tdata, 7)};
                3'd4: begin
                    fields   <= '{dst_mac: dst_mac, ethertype: ethertype, ip_proto: ip_proto,
                                 dst_ip: {dst_ip_high, lane(tdata, 0), lane(tdata, 1)},
                                 dst_port: {lane(tdata, 4), lane(tdata, 5)}};
                    is_ipv4  <= ipv4_frame && tkeep[1];
                    has_port <= ipv4_frame && tkeep[5] && ver_ihl[3:0] == 4'd5 && frag_offset == '0
                             && (ip_proto == PROTO_TCP || ip_proto == PROTO_UDP);
                    done     <= 1'b1;
                end
                default: ;
            endcase
            if (tlast) begin
                beat      <= '0;
                short_end <= beat < 3'd4;
            end
        end
        if (rst) begin
            beat      <= '0;
            done      <= 1'b0;
            short_end <= 1'b0;
        end
    end

    wire unused_ok = &{1'b0, tkeep[7:6], tkeep[4:2], tkeep[0], 1'b0};  // only bytes 33 and 37 matter

endmodule

`default_nettype wire
