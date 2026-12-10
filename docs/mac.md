# Ethernet MAC/PCS latency

All numbers are clock cycles of the 161.13 MHz 10GBASE-R datapath clock (6.206 ns per cycle).

## Baseline: the BSP MAC/PCS, unmodified

Measured by `tb/bsp_check/test_bsp_mac_baseline.py`:
- the path is `bsp_eth_mac_pcs`: AXI4-Stream → TX MAC → PCS → serial loopback → PCS → RX MAC →
  AXI4-Stream;
- both directions share one clock;
- 200 frames of 96–300 bytes, with random gaps, so the 64b/66b gearbox pause (1 cycle in 33) lands
  at every phase;
- bit offsets of 0, 23 and 65 between the transmitted and received words.

The loopback model's own delay is subtracted. The test asserts these spans, so they stay current.

| Boundary | Cycles (min–max) | Stages in the RTL |
|---|---|---|
| AXIS beat 0 valid → XGMII start word (TX MAC) | 4–6 | framing, CRC low, CRC high, output; `tready` is low while the start word goes out |
| AXIS beat 0 valid → XGMII word carrying beat 0 | 5–7 | one word after the start word |
| XGMII start word → encoded start block | 1–2 | encoder register (+1 when a gearbox pause falls on it) |
| Encoded start block → descrambled start block | 5–6 | scrambler, TX gearbox, RX gearbox (incl. block accumulation), descrambler |
| Descrambled start block → XGMII start word | 1 | decoder register |
| XGMII word with bytes 0–7 → AXIS beat 0 (RX MAC) | 7–8 | ring/align 2, hold-for-FCS 2, FCS match 2, output 1 |
| XGMII word with bytes 80–87 → AXIS beat 10 (RX MAC) | 7–8 | the same pipeline, so every beat pays it |
| AXIS TX beat 0 valid → AXIS RX beat 0 (end to end) | 19–21 | all of the above |

What this means for tick-to-trade:
- **The RX MAC alone holds every word for 7–8 cycles (43–50 ns),** mostly to attach the FCS verdict to
  the last beat. A trigger that only needs a few bytes waits for the whole pipeline.
- **The TX MAC needs 4–6 cycles before the start word,** then sends beat 0 one word later.
- The PCS adds about 2 cycles in each direction on top of the gearbox accumulation.

## The MAC properties the design relies on

`mac_properties_hold` in the same test checks:
- **RX streams:** beat 0 leaves the RX MAC before the frame's last word arrives. There is no
  store-and-forward.
- **TX cuts through:** the start word leaves the TX MAC before the frame's last beat is presented.
  It needs no length.
- **Poisoning works:** `tuser` on the last TX beat sends an inverted FCS, and the receiving MAC flags
  it with `tuser` on its last beat.
- **Format:** 64-bit data at 161.13 MHz on both sides.
