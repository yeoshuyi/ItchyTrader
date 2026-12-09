"""Names of the hardware ports and parameters that a register block exposes for its fields.

The SystemVerilog generator and the generic register testbench both use these, so they agree.
"""

from __future__ import annotations

from sw.hal.csr import Access, Block, Field, Register

# AXI4-Lite slave signals, in port order; each port is s_axil_<signal>.
AXIL_SIGNALS = (
    "awaddr",
    "awvalid",
    "awready",
    "wdata",
    "wstrb",
    "wvalid",
    "wready",
    "bresp",
    "bvalid",
    "bready",
    "araddr",
    "arvalid",
    "arready",
    "rdata",
    "rresp",
    "rvalid",
    "rready",
)
AXIL_PORTS = frozenset(f"s_axil_{s}" for s in AXIL_SIGNALS)
FIXED_PORTS = frozenset({"clk", "rst"}) | AXIL_PORTS


def value_port(reg: Register, field: Field) -> str:
    """The port carrying a field's value: `<register>` for a lone field called `value`."""
    if len(reg.fields) == 1 and field.name == "value":
        return reg.name
    return f"{reg.name}_{field.name}"


def set_port(reg: Register, field: Field) -> str:
    """Input that sets bits of a write-1-to-clear field."""
    return f"{value_port(reg, field)}_set"


def strobe_port(reg: Register) -> str:
    """One-cycle pulse when software writes a register that has write-strobe fields."""
    return f"{reg.name}_wr"


def param_name(reg: Register, field: Field) -> str:
    """Module parameter of a `param: true` constant field."""
    return value_port(reg, field).upper()


def has_strobe(reg: Register) -> bool:
    return any(f.access is Access.WO for f in reg.fields)


def port_names(block: Block) -> list[str]:
    """Every field port of the block, in declaration order."""
    names: list[str] = []
    for reg in block.registers:
        for field in reg.fields:
            if field.access is Access.CONST:
                continue
            names.append(value_port(reg, field))
            if field.access is Access.W1C:
                names.append(set_port(reg, field))
        if has_strobe(reg):
            names.append(strobe_port(reg))
    return names
