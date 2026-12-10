"""Formatting shared by the generators, so generated Python passes `ruff format --check`."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def ruff_format(text: str, path: Path, root: Path) -> str:
    """`text` formatted by ruff as the file `path` under the project `root`."""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--stdin-filename", str(path), "-"],
        input=text,
        capture_output=True,
        text=True,
        cwd=root,
        check=True,
    )
    return result.stdout
