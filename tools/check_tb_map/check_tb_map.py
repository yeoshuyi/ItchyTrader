"""Check that the RTL tree is small-module and fully tested.

Rules, for every `rtl/<dir>/<name>.sv`:
- the file declares exactly one module or package, and it is called `<name>`;
- a module (anything that is not a `*_pkg` package) has a cocotb test at `tb/<dir>/test_<name>.py`.

Exit status 1 lists every violation. Packages are covered by the tests of the modules that use them.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_DECL = re.compile(
    r"^\s*(module|package|interface|program)\s+(?:automatic\s+|static\s+)?(\w+)", re.M
)


def declarations(source: str) -> list[tuple[str, str]]:
    """(kind, name) of every module/package/interface/program declared in `source`."""
    return [(m[1], m[2]) for m in _DECL.finditer(_COMMENT.sub("", source))]


def check(root: Path) -> list[str]:
    """Every violation under `root` (the repository root), as human-readable lines."""
    problems: list[str] = []
    rtl = root / "rtl"
    for sv in sorted(rtl.rglob("*.sv")):
        rel = sv.relative_to(rtl)
        decls = declarations(sv.read_text())
        if len(decls) != 1:
            names = ", ".join(f"{k} {n}" for k, n in decls) or "nothing"
            problems.append(f"rtl/{rel}: declares {names}; expected exactly one module or package")
            continue
        kind, name = decls[0]
        if kind not in ("module", "package"):
            problems.append(
                f"rtl/{rel}: declares {kind} {name}; only modules and packages are allowed"
            )
            continue
        if name != sv.stem:
            problems.append(f"rtl/{rel}: declares {kind} {name}; the file must be named {name}.sv")
            continue
        if kind == "package":
            if not name.endswith("_pkg"):
                problems.append(f"rtl/{rel}: package names end in _pkg")
            continue
        test = root / "tb" / rel.parent / f"test_{name}.py"
        if not test.is_file():
            problems.append(f"rtl/{rel}: no testbench at {test.relative_to(root)}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    problems = check(args.root)
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
