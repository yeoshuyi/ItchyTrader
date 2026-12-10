# Tick-to-trade latency budget

Clock cycles are 6.206 ns (161.13 MHz). Numbers come from `tb/top/test_latency_harness.py`:
- the real MAC/PCS RTL on the receive and transmit side;
- the decision stages between them modelled register by register;
- frames of 120–400 bytes starting in lane 0 or 4, 25 triggers per run;
- four read-clock offsets against the recovered receive clock (1 % fast, ±320 ppm, 0.5 % slow).

The test asserts the upper bounds, so a change that adds a register fails CI.

## Boundaries

| Name | From | To |
|---|---|---|
| wire | transceiver word holding the ingress start block | transceiver word holding the order's start block |
| trigger | transceiver word completing the block that holds frame byte 80 (last Order Book ID byte of an Add Order) | the same order word |
| fabric | first frame data out of the RX gearbox (BSP: RX MAC beat 0) | order start block registered for transmit (BSP: TX MAC sees tvalid) |

All three exclude the GTY transceiver's own latency, which is measured on hardware.

## Results (clock offsets within ±320 ppm and 1 % fast)

| Boundary | Low-latency MAC/PCS | BSP MAC/PCS | Saved |
|---|---|---|---|
| wire | 18.0–20.0 cycles (112–124 ns) | 34.0–37.9 cycles (211–235 ns) | about 16–18 cycles (≈ 105 ns) |
| trigger | 6.0–7.0 cycles (37–43 ns) | 22.0–24.9 cycles (137–155 ns) | about 16–18 cycles |
| fabric | 14.0–16.0 cycles (87–99 ns) | 17.0–19.0 cycles (106–118 ns) | 3 cycles, plus the MAC stages the boundary no longer hides |

- **At the fabric boundary the target of under 100 ns is met**, with the safe two-flop synchroniser.
- **About 11 cycles of every wire figure are the 88 bytes up to the trigger byte arriving on the
  line.** No design can remove those.
- **Beyond spec, with a read clock 0.5 % slow:** the clock crossing occasionally holds a block one
  extra cycle, giving at most 17, 8 and 21 cycles.

## Where the trigger-path cycles go (low-latency path)

| Step | Cycles |
|---|---|
| RX gearbox registers the block holding byte 80 (the reference point) | 0 |
| Descramble (combinational) and write into the clock-crossing FIFO | 1 (receive clock) |
| Two-flop synchroniser on the write pointer, phase dependent | 1–2 |
| Compare the last byte straight from the FIFO's early view, match register | 1 |
| Fire condition drives `tstart`; start block into the scrambler register | 1 |
| TX gearbox register: the start block is in the transmitted word (+1 on a gearbox pause) | 1 |

Compared with the BSP path, the changes are:
- the descrambler has no register of its own;
- there is no XGMII decode, no hold-for-FCS and no FCS-delay stages on receive;
- there is no table read after the match;
- the preamble block goes out the same cycle `fire` is decided;
- one register stands between a transmit beat and the gearbox.

## Speculation deadline

A committed order must not leave before the ingress frame's FCS has been checked:
- the verdict arrives 2 cycles after the frame's last beat;
- the poison decision is made on the order's last beat;
- with a 171-byte order, ingress frames of up to **229 bytes including FCS** get their verdict in
  time.

Every cycle saved on the trigger path moves the order's end earlier, so it shrinks this limit by
8 bytes. The test asserts the limit.

## Levers not yet taken

| Lever | Saves | Cost |
|---|---|---|
| One-flop synchroniser (`SYNC_STAGES = 1`) | 1 cycle | needs MTBF sign-off from `report_synchronizer_mtbf` on the full build |
| Start the preamble on a partial match of the trigger bytes | 1 cycle on lane-0 frames | runt fragments on the wire when the last byte does not match |
| GTY buffer bypass (TX and RX) | to be measured | phase-alignment bring-up on hardware |
