// Stream types shared by every packet module.
//
// A packet stream is plain AXI4-Stream on separate ports, named with an s_axis_/m_axis_ prefix:
//   tdata[DATA_W-1:0], tkeep[KEEP_W-1:0], tvalid, tready, tlast, tuser (err: poison -> bad FCS)
// Frames start on lane 0; tkeep is all ones except on the last beat, where it is contiguous from bit
// 0. A module that carries per-frame metadata adds a pkt_meta_t port valid with the first beat.

`default_nettype none

package pkt_pkg;

    localparam int unsigned DATA_W = 64;          // 10GbE datapath
    localparam int unsigned KEEP_W = DATA_W / 8;
    localparam int unsigned TS_W   = 64;          // timestamp width (clock cycles)

    typedef logic [TS_W-1:0] ts_t;

    // Per-frame metadata, valid with the first beat unless noted.
    typedef struct packed {
        logic [1:0]  port;           // line port the frame came from or goes to
        ts_t         ts_sof;         // start-of-frame timestamp
        logic [3:0]  src_id;         // producing block
        logic [3:0]  class_id;       // classifier result
        logic [7:0]  flow_id;        // TCP flow, when the frame belongs to one
        logic        fcs_ok;         // valid with tlast: the frame's FCS checked good
        logic [15:0] ip_total_len;   // IPv4 Total Length, once parsed (0 = not IPv4 / not yet)
    } pkt_meta_t;

endpackage

`default_nettype wire
