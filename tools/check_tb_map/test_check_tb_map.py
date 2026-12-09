"""Tests for the RTL/testbench map check."""

from __future__ import annotations

from pathlib import Path

from tools.check_tb_map.check_tb_map import check, declarations, main


def _write(root: Path, rel: str, text: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_declarations_ignore_comments() -> None:
    src = (
        "// module fake;\n/* package nope;\n*/\nmodule real #(parameter int W = 1) ();\nendmodule\n"
    )
    assert declarations(src) == [("module", "real")]


def test_clean_tree_passes(tmp_path: Path) -> None:
    _write(tmp_path, "rtl/common/pkt_pkg.sv", "package pkt_pkg;\nendpackage\n")
    _write(tmp_path, "rtl/l3_infra/foo.sv", "module foo;\nendmodule\n")
    _write(tmp_path, "tb/l3_infra/test_foo.py")
    assert check(tmp_path) == []
    assert main(["--root", str(tmp_path)]) == 0


def test_missing_testbench_is_reported(tmp_path: Path) -> None:
    _write(tmp_path, "rtl/l3_infra/foo.sv", "module foo;\nendmodule\n")
    _write(tmp_path, "tb/l2_pkt/test_foo.py")  # wrong layer does not count
    assert check(tmp_path) == ["rtl/l3_infra/foo.sv: no testbench at tb/l3_infra/test_foo.py"]
    assert main(["--root", str(tmp_path)]) == 1


def test_two_modules_in_one_file_fail(tmp_path: Path) -> None:
    _write(tmp_path, "rtl/x/foo.sv", "module foo;\nendmodule\nmodule bar;\nendmodule\n")
    _write(tmp_path, "tb/x/test_foo.py")
    (problem,) = check(tmp_path)
    assert "module foo, module bar" in problem


def test_name_must_match_file(tmp_path: Path) -> None:
    _write(tmp_path, "rtl/x/foo.sv", "module bar;\nendmodule\n")
    (problem,) = check(tmp_path)
    assert "must be named bar.sv" in problem


def test_package_needs_pkg_suffix_and_no_test(tmp_path: Path) -> None:
    _write(tmp_path, "rtl/x/types.sv", "package types;\nendpackage\n")
    _write(tmp_path, "rtl/x/good_pkg.sv", "package good_pkg;\nendpackage\n")
    assert check(tmp_path) == ["rtl/x/types.sv: package names end in _pkg"]


def test_interfaces_are_rejected(tmp_path: Path) -> None:
    _write(tmp_path, "rtl/x/bus.sv", "interface bus;\nendinterface\n")
    (problem,) = check(tmp_path)
    assert "only modules and packages" in problem
