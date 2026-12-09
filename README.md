# ItchyTrader

A speculative cut-through tick-to-trade engine for SGX derivatives (Titan) on the Alibaba
AS02MC04 SmartNIC (Kintex UltraScale+ XCKU3P).

- **In:** SGX Titan ITCH market data (MoldUDP64 over UDP multicast) on SFP0, 10GBASE-R.
- **Out:** Titan OUCH orders (SoupBinTCP over TCP) on SFP1, 10GBASE-R.
- **Hot path:** an order frame starts the moment an armed Order Book ID is seen. Rule checks run while
  the frame is on the wire, and a failed check poisons it with a bad FCS. Sequence numbers, order
  tokens and arming credits only advance on frames that commit.
- **Host:** owns TCP setup, login and table contents, and drains a fixed-format event log. During
  bring-up it talks to the card over JTAG; PCIe (XDMA) comes later.

The design is built bottom-up from small generic SystemVerilog modules, each with its own cocotb test.
Exchange-specific knowledge lives only in `proto/*.yaml` and the top layer.

## Status

Early development. See the open issues for what is being worked on.

## Layout

| Path | Contents |
|---|---|
| `bsp/` | Board support package (git submodule): board constraints, Vivado/JTAG scripts, AXI helpers |
| `rtl/` | SystemVerilog, one module per file, by layer (`l0_eth`, `l1_line`, `l2_pkt`, `l3_infra`, ...) |
| `tb/` | cocotb testbenches, mirroring `rtl/` one test per module |
| `proto/` | Protocol field maps: the single source of offsets for RTL and Python |
| `csr/` | Register maps, generated into SystemVerilog and Python |
| `constraints/` | Project constraints on top of the BSP board files |
| `sw/` | Host software (Python) |
| `tools/` | Generators, replay, mock exchange, synthetic feed |
| `docs/` | Design notes, latency budget, hardware evidence |
| `scripts/` | Shell and Tcl helpers |

## Getting started

Requirements: Verilator 5.x, [uv](https://docs.astral.sh/uv/), GNU Make. For builds and hardware:
Vivado ML 2025.1 (the free Standard edition covers the XCKU3P) and a JTAG cable.

```bash
git clone --recurse-submodules https://github.com/yeoshuyi/ItchyTrader.git
cd ItchyTrader
make venv        # Python tools and cocotb in .venv
make lint
make sim
make help        # everything else
```

Board-specific settings, such as the JTAG cable serial, go in an untracked `local.mk`:

```make
JTAG_SERIAL := <your cable serial>
```

## Hardware bring-up

Bitstreams are loaded over JTAG only, so a power cycle restores the board; the configuration flash
is never written.

```bash
make eth-ll-bit     # bring-up design with the low-latency MAC/PCS on both SFP cages
make hw-eth-ll      # load it and run the link test in transceiver loopback (~1 min)
```

By default the transceivers' TX and RX buffers are bypassed and the receive clock crossing uses a
one-flop synchroniser, the lowest-latency variant measured (`docs/mac.md`). `GT_BYPASS=0` and
`SYNC_STAGES=2` select the others; pass the same settings to every target. `make
hw-eth-ll-latency` measures the loop latency through the transceivers. Logs from the board are kept
in `docs/evidence/`.

## Test data

Market data captures are licensed and are never committed. Point `TESTDATA_DIR` at them. Tests that
need them are skipped when it is unset; everything else runs on synthetic data.
