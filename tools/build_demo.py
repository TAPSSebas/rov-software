"""Build the static browser demo of the web interface (for GitHub Pages).

Takes the REAL frontend from rov/web/static, makes its paths relative so it
works from any sub-folder (https://<user>.github.io/<repo>/), and injects
demo/mock_backend.js, which simulates the backend inside the browser.

    python tools/build_demo.py            # -> build/demo/
    python tools/build_demo.py --out DIR

Each rewrite is checked: if the HTML changes so a pattern no longer exists,
the build fails loudly instead of producing a broken demo.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "rov" / "web" / "static"
MOCK = ROOT / "demo" / "mock_backend.js"

# (old, new) replacements applied to both HTML pages
REWRITES = [
    ('href="/static/', 'href="'),
    ('src="/static/', 'src="'),
    ('href="/sensors"', 'href="sensors.html"'),
    ('href="/"', 'href="index.html"'),
    ('<script src="js/telemetry.js"></script>',
     '<script src="js/mock_backend.js"></script>\n  <script src="js/telemetry.js"></script>'),
]
PAGE_ONLY = {"index.html": [(' src="/video/stream.mjpg"', "")]}

DEMO_CSS = """
/* added by tools/build_demo.py */
.demo-tag { text-decoration: none; cursor: pointer; }
"""


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(STATIC, out)
    shutil.copy2(MOCK, out / "js" / "mock_backend.js")

    for page in ("index.html", "sensors.html"):
        path = out / page
        html = path.read_text(encoding="utf-8")
        for old, new in PAGE_ONLY.get(page, []) + REWRITES:
            if old not in html:
                raise SystemExit(f"build_demo: pattern {old!r} not found in {page} - update REWRITES")
            html = html.replace(old, new)
        path.write_text(html, encoding="utf-8", newline="\n")

    with (out / "css" / "common.css").open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(DEMO_CSS)
    (out / ".nojekyll").write_text("", encoding="utf-8")  # serve files as-is on GitHub Pages
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "build" / "demo"))
    out = build(Path(ap.parse_args().out))
    print(f"demo built in {out}")


if __name__ == "__main__":
    main()
