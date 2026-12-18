r"""Build static/flowpilot.ico (the desktop app's icon, 2026-10-29) from the extension's own icons
(extension/icons/icon16/32/48/128.png): one .ico holding the four PNGs, as Windows has read them since Vista.
No Pillow needed.   .venv\Scripts\python.exe tools\build_app_icon.py"""
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZES = (16, 32, 48, 128)
OUT = ROOT / "static" / "flowpilot.ico"


def main() -> None:
    pngs = [(n, (ROOT / "extension" / "icons" / f"icon{n}.png").read_bytes()) for n in SIZES]
    head = struct.pack("<HHH", 0, 1, len(pngs))                     # reserved, type 1 = icon, count
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for n, data in pngs:
        w, h = struct.unpack(">II", data[16:24])                   # the PNG's own size (IHDR)
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    OUT.write_bytes(head + entries + blobs)
    print(f"{OUT} ({len(pngs)} sizes, {OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
