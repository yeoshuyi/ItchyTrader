# Host software

Host software reaches the card through a single 32-bit bus interface. The same code runs against
the card, the RTL in simulation, or a Python model of the card, depending only on which bus it is
given.

```text
 sw/pktio   FramePort (raw frames per port) ─── TapBridge (a port as a Linux interface)
 sw/hal     Nic: link, counters, match table, frame rings          (docs/nic.md)
            CsrBlock: registers by name, from the generated maps   (docs/registers.md)
            CsrBus ──┬── JtagBus    the board, through a Vivado hardware session
                     ├── SimBus     the RTL, through cocotb's AXI-Lite master
                     └── MockNic    a Python model of the card
```

## The bus

`CsrBus` (`sw/hal/csr.py`) is word access at byte addresses: `read32`, `write32`, and runs of
consecutive words, `read_words` and `write_words`. A run is moved in ascending address order. That
order matters for the rings: a 64-bit data word or a 128-bit header lands when its top 32-bit lane
is written. A transport that can batch does a whole run in one exchange.

| Backend | Use | Notes |
|---|---|---|
| `JtagBus` (`sw/hal/jtag.py`) | The board, now | Runs a persistent Vivado Tcl session and drives the BSP's AXI helper. A run of words is one Tcl command. |
| `SimBus` (`sw/hal/sim.py`) | The RTL in cocotb | Runs blocking host code in a thread started with `cocotb.task.bridge`. |
| `MockNic` (`sw/hal/mock_nic.py`) | Host code without the card or a simulator | The NIC's address map in Python, line side included. |
| PCIe | Line-rate traffic, later | Same interface, through XDMA. |

An error response, or a transport that fails, raises `BusError`.

## The NIC driver

```python
from pathlib import Path

from sw.hal.jtag import JtagBus
from sw.hal.nic import Nic

with JtagBus.open(
    serial="<cable serial>", bitstream=Path("build/hw/nic_sync1_byp/top_nic.bit")
) as bus:
    nic = Nic(bus)  # checks the identity and the register map version
    print(nic.link().up(0), nic.counters(0))
    nic.send(1, [frame])  # queues what fits; returns how many
    for f in nic.receive(0):  # RxFrame: data, port, bad, ts_sof
        ...
```

`Nic` reads the ring indices the host owns (`tx_head`, `rx_tail`) from the card when it starts. A
restarted host therefore carries on where the last one stopped, neither repeating nor skipping
frames. Only one `Nic` may drive a card at a time.

`set_match(port, index, entry)` writes a match table entry. It uses the classifier model in
`sw/hal/match.py`, which the testbenches also check the RTL against. The entry is disabled while
its fields change, so no frame meets a half-written entry.

## Without the card

`MockNic` answers the host exactly as the card does:
- the same reset values, indices, drops and counters;
- the same header bits;
- the same error responses.

`tb/nic/test_nic_core.py` keeps it honest by reading every register and error probe from both the
RTL and the mock and comparing the answers.

The line side is Python:
- `arrive(port, frame)` is a frame received on a cage. The match table routes it to the host ring
  and/or `hot[port]`.
- A frame the host sends lands in `wire[port]`. It loops back instead when the port is in near-end
  PMA loopback, or crosses to the other port when `cable` joins them.
- `hold_tx[port]` keeps frames in the transmit ring, so it can fill.

The mock does not model time. A frame is sent as soon as the host hands it over, and the
start-of-frame stamp is a counter that advances by each frame's time on the wire.

## On the simulator

The cocotb test of `nic_core` is driven by the host software itself:

```python
@cocotb.task.bridge
def host() -> None:
    nic = Nic(SimBus(master))  # master: cocotbext.axi AxiLiteMaster
    ...


await host()
```

The host code runs in a thread. Each bus access suspends that thread until the simulated AXI-Lite
transfer completes, and the simulation advances only while the host waits on the bus.

## A port as a network interface

`TapBridge` (`sw/pktio/tap.py`) moves frames between a Linux TAP device and a port's rings. Ping,
arping, tcpdump and the kernel's TCP stack then work on the card's ports. Create the interfaces
once, owned by your user, so neither the bridge nor Vivado needs root:

```bash
sudo ip tuntap add dev itchy0 mode tap user "$USER"
sudo ip tuntap add dev itchy1 mode tap user "$USER"
sudo ip link set itchy0 up && sudo ip link set itchy1 up
make nic-tap                         # load top_nic over JTAG and bridge both ports until Ctrl-C
python -m sw.pktio.tap --mock        # the same, against the mock card with its ports cabled
```

What the bridge does with each frame:
- From the card: a frame with a bad FCS is counted and not passed to the kernel.
- From the kernel: a frame larger than a 2 KB slot is counted and not sent.
- While the transmit ring is full, up to 256 frames from the kernel wait in order; any beyond that
  are counted and dropped.

Over JTAG, expect a few hundred KB/s: enough for ping, ARP and TCP session setup, not for line-rate
traffic. That needs the PCIe host channel.

## The JTAG session

`JtagBus.open` takes care with the board:
- It starts Vivado (`scripts/vivado_env.sh` finds it), sources the BSP's board and AXI helpers, and
  opens the board.
- It uses only the JTAG cable named by `serial` or `$JTAG_SERIAL`. It never auto-detects, because
  auto-detection opens every cable on the hardware server.
- The BSP refuses a target that is not an XCKU3P.
- A bitstream is loaded over JTAG, which is volatile. The configuration flash is never written.

The session stays open, so each access costs one Tcl round trip rather than a Vivado start.
`sw/hal/test_jtag.py` checks the protocol with `tclsh` in Vivado's place: the BSP's real AXI helper
runs on fake hardware-manager commands.
