"""Tests for the Verilator lint wrapper."""

from __future__ import annotations

from pathlib import Path

from tools.lint_sv.lint_sv import command, modules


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
