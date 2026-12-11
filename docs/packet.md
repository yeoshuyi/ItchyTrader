# Packet helpers

The hot path's view of a frame, built from the receiver's lane-0 aligned stream (`rtl/l2_pkt`).

## Header parser

`hdr_parse_l2l4` reads a frame's Ethernet, IPv4 and UDP or TCP headers as the beats arrive.

| Header | What it gives |
|---|---|
| Ethernet (`eth_parse`) | Destination, source, one optional 802.1Q tag, the ethertype, where the next header starts |
| IPv4 (`ipv4_parse`) | Every field, options included in the length; whether the header checksum is right; whether the packet is a fragment; where the next header starts |
| UDP or TCP (`l4_parse`) | Ports and checksum; the UDP length, or the TCP sequence, ack, header length, flags, window and urgent pointer; where the payload starts |

**Timing.** A header's `valid` rises in the cycle after the beat that brings its last byte. Its
fields come with it, and both hold until the next frame's first beat, so they can be used at
`tlast` and after. A header that is absent, cut short by the end of the frame, or longer than the
window never becomes valid.

**How it works.**
- The frame's first 80 bytes are kept in a register window as they arrive, with a count of the
  bytes seen. Each layer's decoder reads the window at the offset the layer below gives.
- Those offsets are registered. Each is known at least two beats before the header that needs it is
  complete, so this costs no latency and keeps the decode logic shallow.
- The IPv4 checksum is summed as the header streams in, four words a beat, and folded once at the
  end. Adding up to 30 words in one cycle at the end of the header would not meet timing at
  161 MHz.

**Limits.**
- IPv4 needs ethertype 0x0800 behind at most one VLAN tag.
- UDP and TCP are parsed only when the packet is not a fragment: a later fragment has no UDP or TCP
  header, and a first one may be cut short.
- 80 bytes holds a tagged frame with a 20-byte IPv4 header and a TCP header with 20 bytes of
  options. Longer headers are not parsed; `WIN` can be raised.

**Tests.**
- Each decoder runs on random frames, cut at random lengths, with stale bytes beyond those seen.
- The streaming test checks every cycle of 600 frames with gaps and null last beats: each output
  must equal the model for the bytes seen so far, which pins the latency to the cycle.
- The model (`tb/lib/l2l4.py`) is itself checked against scapy.
- The frames cover tags, IPv4 options with random bytes, fragments, bad checksums, UDP, TCP with
  options, ICMP, ARP and IPv6.
- `make ooc MOD=hdr_parse_l2l4` synthesises it alone in Vivado and checks timing at 161.13 MHz.
