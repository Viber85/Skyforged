"""Use the pinned runtime's PAD_FILE protocol; no host virtual device or root."""
import os
from pathlib import Path

MASKS = {"cross": 0x4000, "circle": 0x2000, "square": 0x8000, "triangle": 0x1000,
         "start": 0x0008, "select": 0x0001, "up": 0x0010, "down": 0x0040,
         "left": 0x0080, "right": 0x0020, "l1": 0x0400, "r1": 0x0800,
         "l2": 0x0100, "r2": 0x0200, "l3": 0x0002, "r3": 0x0004}


def send(path, button):
    if not isinstance(button, str) or button not in MASKS:
        raise ValueError("Unsupported virtual button")
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("Virtual controller is not active")
    if path.stat().st_size:
        raise ValueError("Previous press is still pending; wait for the guest to poll input")
    tmp = path.with_suffix(".tmp")
    try:
        # PAD_FILE accepts the packed mask and number of fresh guest reports.
        with tmp.open("w", encoding="ascii") as f:
            f.write(f"0x{MASKS[button]:04X} 12\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
