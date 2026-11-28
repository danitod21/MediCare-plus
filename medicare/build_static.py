"""Build static/css/bundle.min.css = Bootstrap 5.3 reboot + grid (MIT) + app.css, minified, in ONE request.
Run after editing assets/css/app.css:  python build_static.py
"""
import re
from pathlib import Path

here = Path(__file__).parent
src, dest = here / "assets" / "css", here / "static" / "css"


def minify(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{};:,>])\s*", r"\1", css)
    return css.replace(";}", "}").strip()


parts = [(src / "vendor" / n).read_text() for n in ("bootstrap-reboot.min.css", "bootstrap-grid.min.css")]
out = "/*! Bootstrap v5.3.3 reboot+grid, MIT */" + "".join(minify(p) for p in parts) + minify((src / "app.css").read_text())
(dest / "bundle.min.css").write_text(out)
print(f"bundle.min.css: {len(out) / 1024:.1f} KB")
