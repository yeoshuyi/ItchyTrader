"""Tests for the Verilator lint wrapper."""

from __future__ import annotations

from pathlib import Path

from tools.lint_sv.lint_sv import command, modules, vivado_rules


def test_modules_skip_packages(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x_pkg.sv").write_text("package x_pkg;\nendpackage\n")
    (tmp_path / "a" / "x.sv").write_text("module x;\nendmodule\n")
    assert [p.name for p in modules(tmp_path)] == ["x.sv"]


def test_command_sets_top_and_ends_with_the_file() -> None:
    target = Path("/repo/rtl/l3_infra/ts_counter.sv")
    cmd = command(target)
    assert cmd[:3] == ["verilator", "--lint-only", "-Wall"]
    assert cmd[cmd.index("--top-module") + 1] == "ts_counter"
    assert cmd[-1] == str(target)


def test_selects_on_function_calls_are_caught() -> None:
    """Vivado rejects f(x)[i] ("select on function call"); Verilator accepts it."""
    text = (
        "x = b(0)[7:4];\n"
        "logic [3:0] y;  // f(a)[1] in a comment is fine\n"
        "z = {b(12)[0], $countones(v)[2:0]};\n"
        "function automatic logic [7:0] b(input logic [7:0] k);\n"
        "w = win[8 * i +: 8];\n"
        "always_ff @(posedge clk) begin\n"
        "/* g(1)[0] */ q = f(g(1))[3];\n"
    )
    found = vivado_rules(text)
    assert [r.split(":")[0] for r in found] == ["line 1", "line 3", "line 3", "line 7"]


def test_complements_inside_width_casts_are_caught() -> None:
    """17'(~x) widens x before ~, so its new upper bits are ones."""
    text = (
        "a = 17'(~sum) + b;\nc = AW'( ~hc);\nd = 17'(not_sum);\ne = ~x;\nf = (y)'(~z);\n"
        "g = 22'(c ? ~w : w);\nh = 16'(x) & ~y;\ni = 8'(f(a) + ~b);\n"
    )
    found = [r.split(":")[0] for r in vivado_rules(text)]
    assert found == ["line 1", "line 2", "line 5", "line 6", "line 8"]
