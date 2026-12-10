"""Unit tests for protogen: YAML checking, generated text and the check mode."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from sw.proto.model import Kind, Status
from tb.runner import LINT_CONFIG
from tools.protogen import gen_py, gen_sv, protogen
from tools.protogen.model import ProtoError, load, parse

TESTDATA = Path(__file__).parent / "testdata"


def _field(
    name: str, offset: int, size: int = 1, kind: str = "uint", **extra: Any
) -> dict[str, Any]:
    return {"name": name, "offset": offset, "size": size, "kind": kind, **extra}


def _msg(name: str, *fields: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"name": name, "fields": list(fields), **extra}


def _proto(*messages: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "protocol": "demo",
        "status": "unverified",
        "source": "A specification",
        "messages": list(messages) or [_msg("m", _field("a", 1), type="M")],
    }
    data.update(overrides)
    return data


def test_parse_builds_the_model() -> None:
    protocol = load(TESTDATA / "demo.yaml")
    assert protocol.status is Status.UNVERIFIED
    quote = protocol.by_type("Q")
    assert quote.length == 20
    assert quote.field("price").none == 0x80000000
    assert quote.field("count").kind is Kind.NUMERIC
    assert protocol.message("header").length == 18
    assert protocol.message("data").variable and protocol.message("data").length == 1


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (_proto(protocol="Demo"), "lower case"),
        (_proto(status="checked"), "status"),
        (_proto(source=" "), "source"),
        (_proto(extra=1), "unknown key"),
        (_proto(messages=[]), "non-empty"),
        (_proto(_msg("m", _field("a", 2), type="M")), "gap before a"),
        (_proto(_msg("m", _field("a", 1, 2), _field("b", 2), type="M")), "overlap at b"),
        (_proto(_msg("m", _field("a", 1))), r"gap before a \(offset 1, expected 0\)"),
        (_proto(_msg("m", _field("a", 0), type="M")), "overlap at a"),
        (_proto(_msg("m", _field("a", 1), _field("a", 2), type="M")), "duplicate field"),
        (_proto(_msg("m", type="M"), _msg("n", type="M")), "share a type"),
        (_proto(_msg("m", type="M"), _msg("m", type="N")), "duplicate message"),
        (_proto(_msg("m", type="MM")), "one printable character"),
        (_proto(_msg("m")), "needs fields"),
        (_proto(_msg("m", _field("a", 1, 9), type="M")), "at most 8"),
        (_proto(_msg("m", _field("a", 1, 2, "alpha", none=0), type="M")), "only integer"),
        (_proto(_msg("m", _field("a", 1, 1, none=0x100), type="M")), "does not fit"),
        (_proto(_msg("m", _field("a", 1, 1, "bcd"), type="M")), "kind"),
        (_proto(_msg("m", _field("a", 1, 0), type="M")), "at least 1"),
    ],
)
def test_parse_rejects(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ProtoError, match=message):
        parse(data)


def test_load_wants_the_file_named_after_the_protocol(tmp_path: Path) -> None:
    path = tmp_path / "other.yaml"
    shutil.copy(TESTDATA / "demo.yaml", path)
    with pytest.raises(ProtoError, match=r"demo\.yaml"):
        load(path)


def test_sv_package_has_every_offset() -> None:
    text = gen_sv.generate(load(TESTDATA / "demo.yaml"), "demo.yaml")
    assert "package demo_pkg;" in text and text.rstrip().endswith("endpackage")
    assert "localparam bit VERIFIED = 1'b0;" in text
    for line in [
        "localparam logic [7:0]  QUOTE_TYPE        = 8'h51;",
        "localparam int unsigned QUOTE_LEN         = 20;",
        "localparam int unsigned QUOTE_PRICE_OFF   = 5;",
        "localparam int unsigned QUOTE_PRICE_SIZE  = 4;",
        "localparam int unsigned HEADER_SEQUENCE_OFF  = 10;",
        "localparam int unsigned DATA_LEN  = 1;",
    ]:
        assert line in text, line
    assert all(len(line) <= 100 for line in text.splitlines())


def test_sv_constant_name_clash_is_an_error() -> None:
    protocol = parse(
        _proto(
            _msg("a_b", _field("c", 1), type="M"),
            _msg("a", _field("b_c", 1), type="N"),
        )
    )
    with pytest.raises(ProtoError, match=r"A_B_C_OFF.*clash"):
        gen_sv.generate(protocol, "demo.yaml")


@pytest.mark.skipif(shutil.which("verilator") is None, reason="needs Verilator")
def test_sv_package_compiles(tmp_path: Path) -> None:
    sv = tmp_path / "demo_pkg.sv"
    sv.write_text(gen_sv.generate(load(TESTDATA / "demo.yaml"), "demo.yaml"))
    cmd = ["verilator", "--lint-only", "-Wall", str(LINT_CONFIG), str(sv)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_python_tables_round_trip() -> None:
    protocol = load(TESTDATA / "demo.yaml")
    namespace: dict[str, Any] = {}
    exec(gen_py.tables(protocol, "demo.yaml"), namespace)
    assert namespace["PROTOCOL"] == protocol


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "proto").mkdir(parents=True)
    shutil.copy(TESTDATA / "demo.yaml", root / "proto")
    shutil.copy(Path(protogen.ROOT) / "pyproject.toml", root)
    return root


def test_generate_then_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path)
    assert protogen.main(["--root", str(root), "--check"]) == 1
    assert "out of date" in capsys.readouterr().err
    assert protogen.main(["--root", str(root)]) == 0
    for rel in ["rtl/proto/demo_pkg.sv", "sw/proto/fields/demo.py"]:
        assert (root / rel).read_text().count(protogen.GENERATED_MARK) == 1
    assert protogen.main(["--root", str(root), "--check"]) == 0
    sv = root / "rtl" / "proto" / "demo_pkg.sv"
    sv.write_text(sv.read_text() + "\n")
    assert protogen.main(["--root", str(root), "--check"]) == 1


def test_check_reports_outputs_without_yaml(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(tmp_path)
    assert protogen.main(["--root", str(root)]) == 0
    (root / "proto" / "demo.yaml").unlink()
    assert protogen.main(["--root", str(root), "--check"]) == 1
    assert "no YAML generates" in capsys.readouterr().err


def test_bad_yaml_exits_2(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "proto" / "demo.yaml").write_text("protocol: demo\n")
    assert protogen.main(["--root", str(root), "--check"]) == 2
