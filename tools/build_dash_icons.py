r"""Build the Phosphor sprite for the dashboard (static/index.html of FlowPilot-Extension).
Icons come from static/kit/icons/*.svg first (the kit's own files), else from the local
@phosphor-icons/react package (regular weight, MIT). Writes the block between the
<!-- icons:begin --> / <!-- icons:end --> markers of index.html."""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "static"
KIT_ICONS = ROOT / "kit" / "icons"
DEFS = Path(os.environ.get("PHOSPHOR_DEFS_DIR", "<PHOSPHOR_ICONS_REACT_DEFS_DIR>"))
names = sys.argv[1].split(",")


def pascal(n):
    return "".join(p[:1].upper() + p[1:] for p in n.split("-"))


def camel_to_kebab(k):
    return re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), k)


syms = []
for n in sorted(set(x.strip() for x in names if x.strip())):
    f = KIT_ICONS / f"{n}.svg"
    if f.exists():
        svg = f.read_text(encoding="utf-8")
        vb = re.search(r'viewBox="([^"]+)"', svg).group(1)
        inner = re.sub(r"^.*?<svg[^>]*>|</svg>\s*$", "", svg, flags=re.S).strip()
        syms.append(f'<symbol id="ph-{n}" viewBox="{vb}">{inner}</symbol>')
        continue
    src = (DEFS / f"{pascal(n)}.es.js").read_text(encoding="utf-8")
    i = src.index('"regular"')
    j = src.find('"thin"', i)
    chunk = src[i:j if j > 0 else len(src)]
    parts = []
    for tag, body in re.findall(r'createElement\(\s*"(\w+)",\s*\{(.*?)\}\s*\)', chunk, flags=re.S):
        attrs = " ".join(f'{camel_to_kebab(k)}="{v}"' for k, v in re.findall(r'(\w+):\s*"([^"]*)"', body))
        parts.append(f"<{tag} {attrs}/>")
    if not parts:
        raise SystemExit(f"no elements for {n}")
    syms.append(f'<symbol id="ph-{n}" viewBox="0 0 256 256">{"".join(parts)}</symbol>')

block = ('<!-- icons:begin (Phosphor Icons, MIT: static/kit/icons + the regular weight of @phosphor-icons; '
         'used as <svg class="ic"><use href="#ph-NAME"/></svg>, see js/ui.js icon()) -->\n'
         '<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>\n' + "\n".join(syms) + "\n</defs></svg>\n<!-- icons:end -->")
page = ROOT / "index.html"
html = page.read_text(encoding="utf-8")
if "<!-- icons:begin" not in html:
    raise SystemExit("markers missing in index.html")
html = re.sub(r"<!-- icons:begin.*?<!-- icons:end -->", lambda m: block, html, flags=re.S)
page.write_text(html, encoding="utf-8")
print(len(syms), "icons,", len(block) // 1024, "KB")
