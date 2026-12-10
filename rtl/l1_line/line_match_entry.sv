// One key of the receive classifier's match table: does a frame's header match it?
//
// Each field compares under its mask. The IPv4 fields exist only for IPv4 frames, and the port only
// for UDP or TCP over IPv4 with no options and no fragment offset; a field that doesn't exist
// matches only a zero mask.
// Parameters : none
// Latency    : 0 cycles (combinational)
// Back-press.: none
// Resources  : about 120 XOR/AND bits and their reduction

`default_nettype none

module line_match_entry
    import line_pkg::*;
(
    input  match_key_t   key,
    input  hdr_fields_t  fields,
    input  wire          is_ipv4,
    input  wire          has_port,
    output logic         match
);

    // A field differs from the entry's value where a mask bit is set.
    wire mac_diff   = |((fields.dst_mac   ^ key.value.dst_mac)   & key.mask.dst_mac);
    wire type_diff  = |((fields.ethertype ^ key.value.ethertype) & key.mask.ethertype);
    wire proto_diff = |((fields.ip_proto  ^ key.value.ip_proto)  & key.mask.ip_proto);
    wire ip_diff    = |((fields.dst_ip    ^ key.value.dst_ip)    & key.mask.dst_ip);
    wire port_diff  = |((fields.dst_port  ^ key.value.dst_port)  & key.mask.dst_port);

    // Fields the frame doesn't have match only a zero mask.
    wire proto_ok = key.mask.ip_proto == '0 || (is_ipv4 && !proto_diff);
    wire ip_ok    = key.mask.dst_ip   == '0 || (is_ipv4 && !ip_diff);
    wire port_ok  = key.mask.dst_port == '0 || (has_port && !port_diff);

    assign match = key.enable && !mac_diff && !type_diff && proto_ok && ip_ok && port_ok;

endmodule

`default_nettype wire
