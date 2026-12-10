// Types shared by the line-side modules: the header fields frames are classified on, and one entry
// of the classifier's match table.

`default_nettype none

package line_pkg;

    localparam int unsigned MAX_SINKS = 8;  // sinks a classifier can route to

    // Header fields, in network byte order (the first byte on the wire is the most significant).
    typedef struct packed {
        logic [47:0] dst_mac;
        logic [15:0] ethertype;
        logic [7:0]  ip_proto;   // IPv4 frames only
        logic [31:0] dst_ip;     // IPv4 frames only
        logic [15:0] dst_port;   // UDP and TCP over IPv4 with no options, first fragment only
    } hdr_fields_t;

    // What an entry matches: a field compares equal where its mask bit is set,
    // (field ^ value) & mask == 0. A zero mask matches anything, including frames the field
    // doesn't exist in.
    typedef struct packed {
        logic        enable;
        hdr_fields_t value;
        hdr_fields_t mask;
    } match_key_t;

    // One entry of the match table: its key and where a matching frame goes.
    typedef struct packed {
        match_key_t           key;
        logic [MAX_SINKS-1:0] sinks;
        logic                 mirror;  // also send a matching frame to the host sink
    } match_entry_t;

endpackage

`default_nettype wire
