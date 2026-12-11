// Types of the cut-through header parsers (hdr_parse_l2l4): the fields of each header, in network
// byte order (the first byte on the wire is the most significant), and where the next one starts.

`default_nettype none

package l2_pkt_pkg;

    localparam int unsigned WIN_BYTES = 80;  // frame bytes the parsers can see (window)
    localparam int unsigned OFF_W     = 8;   // bits of a byte offset within a frame

    typedef struct packed {
        logic [47:0]      dst;
        logic [47:0]      src;
        logic             vlan;       // one 802.1Q tag (0x8100) was present
        logic [15:0]      tci;        // its tag control information, 0 without a tag
        logic [15:0]      ethertype;  // after the tag, if any
        logic [OFF_W-1:0] l3_off;     // where the next header starts: 14, or 18 with a tag
    } eth_hdr_t;

    typedef struct packed {
        logic [3:0]       ihl;        // header length in 32-bit words (5 without options)
        logic [7:0]       tos;
        logic [15:0]      total_len;
        logic [15:0]      id;
        logic             df;
        logic             mf;
        logic [12:0]      frag_off;   // in 8-byte units
        logic [7:0]       ttl;
        logic [7:0]       proto;
        logic [15:0]      csum;
        logic [31:0]      src;
        logic [31:0]      dst;
        logic             csum_ok;    // the header checksum, over all ihl words, is right
        logic             fragment;   // mf or an offset: only part of a datagram
        logic [OFF_W-1:0] l4_off;     // where the next header starts
    } ipv4_hdr_t;

    typedef struct packed {
        logic             udp;
        logic             tcp;
        logic [15:0]      src_port;
        logic [15:0]      dst_port;
        logic [15:0]      csum;
        logic [15:0]      udp_len;    // UDP only
        logic [31:0]      seq;        // TCP only from here
        logic [31:0]      ack;
        logic [3:0]       data_off;   // TCP header length in 32-bit words
        logic [8:0]       flags;      // NS CWR ECE URG ACK PSH RST SYN FIN
        logic [15:0]      window;
        logic [15:0]      urgent;
        logic [OFF_W-1:0] payload_off;
    } l4_hdr_t;

endpackage

`default_nettype wire
