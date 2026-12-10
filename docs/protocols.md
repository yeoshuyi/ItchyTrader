# Protocol layouts

Every byte offset the design uses comes from one place: a YAML description per protocol in
`proto/`. `make gen` turns each one into:

| Output | What it is |
|---|---|
| `rtl/proto/<protocol>_pkg.sv` | A SystemVerilog package of offsets and sizes for the RTL |
| `sw/proto/fields/<protocol>.py` | The same layouts for host software (`PROTOCOL`) |

The RTL's field taps and parsers, the host codecs, the order book and the test models all read
these, so hardware and software cannot disagree about a layout, and no offset is written as a
literal anywhere else. The generated files are committed. `make gen-check` (also run in CI) fails if
any of them no longer matches its YAML.

| File | Protocol |
|---|---|
| `proto/moldudp64.yaml` | MoldUDP64 framing of the market-data feed, and re-requests |
| `proto/sgx_titan_itch.yaml` | SGX Titan market data (ITCH and the GLIMPSE end-of-snapshot message) |
| `proto/soupbintcp.yaml` | SoupBinTCP session layer of the order-entry connection |
| `proto/sgx_titan_ouch.yaml` | SGX Titan order entry (OUCH) |

## Status

Each file says whether its layouts have been checked against the exchange's specification:
- `status: unverified` (all four today): the layouts are the Genium INET baseline and the public
  MoldUDP64 and SoupBinTCP specifications. They are good enough to build and test against, but not
  to trade on.
- `status: verified`: every field has been checked against the document named in `source`, and the
  version is recorded in [specs/VERSIONS.md](specs/VERSIONS.md).

The RTL sees this as `VERIFIED` in each package, and host software as `PROTOCOL.status`.

## Describing a protocol

```yaml
protocol: sgx_titan_itch          # file name must be sgx_titan_itch.yaml
description: What the protocol carries.
status: unverified
source: The specification the layouts come from or are checked against.
messages:
  - name: add_order
    type: A                       # the type byte at offset 0; leave out for a header record
    description: A new visible order.
    fields:
      - {name: timestamp_ns, offset: 1, size: 4, kind: uint}
      - {name: order_book_id, offset: 13, size: 4, kind: uint}
      - {name: price, offset: 30, size: 4, kind: int, none: 0x80000000}
  - name: sequenced_data
    type: S
    variable: true                # a payload follows the fixed fields
    fields: []
```

- Offsets are bytes from the start of the message. A typed message has its type byte at 0, so its
  first field is at 1.
- The fields must cover the message in order with no gaps or overlaps. Unknown bytes get a
  `reserved_<n>` field, so every byte is accounted for and a typo in an offset is an error.
- Integers are big-endian.

| Kind | Encoding |
|---|---|
| `uint` | unsigned binary, 1 to 8 bytes |
| `int` | two's complement binary, 1 to 8 bytes |
| `alpha` | ASCII, left-justified, padded with spaces |
| `numeric` | ASCII decimal digits, right-justified, padded with spaces |

`none` gives the raw bit pattern that means "no value" (for example `0x80000000` for a price that
is not set). Python decodes it as `None`.

## What is generated

For every message the package has:
- `<MESSAGE>_TYPE` (if it has a type byte);
- `<MESSAGE>_LEN`, the fixed part including the type byte;
- `<MESSAGE>_<FIELD>_OFF` and `<MESSAGE>_<FIELD>_SIZE` for every field.

For example, `ADD_ORDER_ORDER_BOOK_ID_OFF = 13`. `make gen` rejects a description whose names would
give two constants the same name.

In Python, every message encodes and decodes through the field model:

```python
from sw.proto.fields.sgx_titan_itch import PROTOCOL as ITCH

add = ITCH.by_type("A")
values = add.decode(message_bytes)  # {"order_book_id": 1234, "price": None, ...}
raw = add.encode(values)
```
