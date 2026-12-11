"""Lint every RTL module with Verilator (`--lint-only -Wall`), each as its own top level.

Packages are compiled ahead of every module; other modules are found through `-y` on the RTL
directories. Any warning fails the run. A source check runs beside it for constructs Verilator
accepts but Vivado synthesis rejects.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tb.runner import BOARD_STUBS, LINT_CONFIG, RTL, packages, rtl_dirs


def modules(rtl: Path = RTL) -> list[Path]:
    """Every module file under `rtl` (all .sv files except packages)."""
    return sorted(p for p in rtl.rglob("*.sv") if not p.stem.endswith("_pkg"))


def command(module: Path) -> list[str]:
    """The Verilator lint command for one module file."""
    cmd = ["verilator", "--lint-only", "-Wall", "--quiet", "--top-module", module.stem]
    cmd.append(str(LINT_CONFIG))
    for d in rtl_dirs():
        cmd += ["-y", str(d)]
    cmd += [str(p) for p in packages()]
    if module.parent.name == "board":
        cmd += [str(p) for p in BOARD_STUBS]
    cmd.append(str(module))
    return cmd


# A bit or part select on a function call's result, such as f(x)[3:0]: Vivado rejects it
# ("select on function call violates IEEE 1800 syntax"); Verilator does not.
_CALL_SELECT = re.compile(r"(?:\b[A-Za-z_]\w*|\$\w+)\s*\((?:[^;()]|\([^;()]*\))*\)\s*\[")
_COMMENT = re.compile(r"//.*?$|/\*.*?\*/", re.S | re.M)


def vivado_rules(text: str) -> list[str]:
    """Constructs in `text` that Verilator accepts but Vivado rejects, one message per line."""
    code = _COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text)
    return [
        f"line {code.count(chr(10), 0, m.start()) + 1}: select on a function call "
        f"({m.group().strip()}); assign the result to a variable first"
        for m in _CALL_SELECT.finditer(code)
    ]


def lint(module: Path) -> tuple[Path, int, str]:
    result = subprocess.run(command(module), capture_output=True, text=True, check=False)
    rules = vivado_rules(module.read_text())
    output = result.stdout + result.stderr + "".join(f"{r}\n" for r in rules)
    return module, result.returncode or int(bool(rules)), output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path, help="module files (default: all)")
    args = parser.parse_args(argv)
    files = [f.resolve() for f in args.files] or modules()
    failed = 0
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        for module, code, output in pool.map(lint, files):
            if code != 0:
                failed += 1
                print(f"--- {module.relative_to(RTL.parent)}\n{output}", file=sys.stderr)
    print(f"lint_sv: {len(files) - failed}/{len(files)} modules clean")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
