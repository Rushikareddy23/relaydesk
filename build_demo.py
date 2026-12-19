"""Build docs/index.html: the same UI as the server, running entirely in the browser.

The page inlines static/style.css, runbooks.json, static/offline.js (a mirror of triage.py
and the app.py routes) and static/app.js. GitHub Pages serves it from the docs/ folder.
Run after changing anything in static/, runbooks.json or triage.py:  python build_demo.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"


def inline_script(code):
    return "<script>\n" + code.replace("</script", "<\\/script") + "\n</script>"


def build():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    runbooks = json.dumps(json.loads((ROOT / "runbooks.json").read_text(encoding="utf-8-sig")))
    page = page.replace('<link rel="stylesheet" href="/style.css">',
                        "<style>\n" + (STATIC / "style.css").read_text(encoding="utf-8") + "</style>")
    page = page.replace('  <script defer src="/app.js"></script>\n', "")
    scripts = "\n".join([
        inline_script("window.RELAYDESK_RUNBOOKS = " + runbooks + ";"),
        inline_script((STATIC / "offline.js").read_text(encoding="utf-8")),
        inline_script((STATIC / "app.js").read_text(encoding="utf-8")),
    ])
    page = page.replace("</body>", scripts + "\n</body>")
    out = ROOT / "docs" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


if __name__ == "__main__":
    print("Wrote", build().relative_to(ROOT))
