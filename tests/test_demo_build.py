"""The GitHub Pages demo must keep building when the real frontend changes."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("build_demo", ROOT / "tools" / "build_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_demo_builds_with_relative_paths(tmp_path):
    out = _load().build(tmp_path / "demo")
    for page in ("index.html", "sensors.html"):
        html = (out / page).read_text(encoding="utf-8")
        assert '"/static/' not in html          # no absolute paths left
        assert 'href="/"' not in html
        # mock backend must load before the real telemetry client
        assert html.index("js/mock_backend.js") < html.index("js/telemetry.js")
    assert (out / "js" / "mock_backend.js").exists()
    assert (out / "js" / "aquarium.js").exists()
    assert (out / ".nojekyll").exists()
    assert "/video/stream.mjpg" not in (out / "index.html").read_text(encoding="utf-8")
