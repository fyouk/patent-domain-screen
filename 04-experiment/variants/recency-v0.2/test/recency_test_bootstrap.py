"""Make the isolated variant package importable in every test entry mode."""

from __future__ import annotations

import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1] / "code"
code_directory = str(CODE_DIR)
if code_directory not in sys.path:
    sys.path.insert(0, code_directory)
