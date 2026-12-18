r"""Rebuild the icon sprite inside static/kit/index.html from static/kit/icons/*.svg (Phosphor Icons, MIT).
Each icon becomes <symbol id="ph-<name>">, used as <svg class="ic"><use href="#ph-<name>"/></svg>. Run after adding an icon:
  .venv\Scripts\python.exe tools\build_kit_icons.py"""
import re
from pathlib import Path

KIT = Path(__file__).resolve().parents[1] / "static" / "kit"
syms = []
for f in sorted((KIT / "icons").glob("*.svg")):
    svg = f.read_text(encoding="utf-8")
    vb = re.search(r'viewBox="([^"]+)"', svg).group(1)
    inner = re.sub(r"^.*?<svg[^>]*>|</svg>\s*$", "", svg, flags=re.S).strip()
    syms.append(f'<symbol id="ph-{f.stem}" viewBox="{vb}">{inner}</symbol>')
block = '<!-- icons:begin (tools/build_kit_icons.py; Phosphor Icons, MIT, static/kit/icons) -->\n<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>\n' + "\n".join(syms) + "\n</defs></svg>\n<!-- icons:end -->"
page = KIT / "index.html"
html = page.read_text(encoding="utf-8")
html = re.sub(r"<!-- icons:begin.*?<!-- icons:end -->", lambda m: block, html, flags=re.S)
page.write_text(html, encoding="utf-8")
print(len(syms), "icons,", len(block) // 1024, "KB")
