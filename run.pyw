"""Windows entry point. Launch with pythonw so no console window stays open."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mstrwatch.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
