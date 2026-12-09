"""Compose one web MES page: the AppSmith widget's HTML/CSS/JS (unchanged, from mes_web/pages/) plus the bridge.

Pure Python with no Frappe import, so the Playwright tests (appsmith/tools/check_web_pages.js) render exactly what
ERPNext serves:  python -m mes_web.render <slug> '<config json>'  (run from repos/mes_web).
"""
import html
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
PAGES_DIR = HERE / "pages"
WEB_DIR = HERE / "web"

# Strings in the export that name the ERPNext and plant it was built against (the same list mesbox.app_replacements
# rewrites when it imports the app into AppSmith).
EXPORT_DESK = "http://localhost:8000/desk/"
EXPORT_PUBLIC = "http://localhost:8000"
EXPORT_PLANT = "P1 Shah Alam Plant"
EXPORT_BRAND = "SHRDC"
EXPORT_COMPANY = "SHRDC"


def manifest():
    return json.loads((PAGES_DIR / "pages.json").read_text(encoding="utf-8"))


def pages():
    return manifest()["pages"]


def page_by_slug(slug):
    return next((p for p in pages() if p["slug"] == slug), None)


def replacements(origin, desk_path="/desk/", plant=None, company=None, brand=None):
    """(old, new) pairs, as mesbox.app_replacements: ERPNext links point at this same ERPNext (the page's origin)."""
    pairs = [(EXPORT_DESK, origin.rstrip("/") + desk_path), (EXPORT_PUBLIC, origin.rstrip("/"))]
    if plant and plant != EXPORT_PLANT:
        p = html.escape(plant, quote=True)
        pairs += [(EXPORT_PLANT, p), ("MES · P1 Shah Alam</b>", f"MES · {p}</b>")]
    if brand and brand != EXPORT_BRAND:
        pairs.append(("</i>SHRDC</div>", f"</i>{html.escape(brand, quote=True)}</div>"))
    if company and company != EXPORT_COMPANY:
        pairs.append((" · company SHRDC<", f" · company {html.escape(company, quote=True)}<"))
    return pairs


def _apply(text, pairs):
    for old, new in pairs:
        text = text.replace(old, new)
    return text


def _script(js):
    # A literal "</script" would end the element early (the widget never has one, but be safe).
    return "<script>\n" + js.replace("</script", "<\\/script") + "\n</script>"


def render(slug, config, pairs=()):
    """The full HTML document for page `slug`. `config` becomes window.__MES_WEB__ (user, csrf, desk ...).
    Holds no secret: the session cookie authenticates the calls, the CSRF token is per session."""
    page = page_by_slug(slug)
    if not page:
        raise KeyError(slug)
    read = lambda name: (PAGES_DIR / name).read_text(encoding="utf-8")
    cfg = dict(config)
    cfg.update({"page": page["name"], "slug": slug, "events": page["events"], "camera": page["camera"],
                "pages": [{"name": p["name"], "slug": p["slug"]} for p in pages()]})
    cfg_json = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
    css = _apply(read(f"{slug}.css"), pairs).replace("</style", "<\\/style")
    body = _apply(read(f"{slug}.html"), pairs)
    js = _apply(read(f"{slug}.js"), pairs)
    title = html.escape(f"MES · {page['name']}")
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="robots" content="noindex">',
        f"<title>{title}</title>",
        "<style>\n" + css + "\n</style>",
        "</head>",
        "<body>",
        body,
        _script("window.__MES_WEB__ = " + cfg_json + ";"),
        _script((WEB_DIR / "mes-bridge.js").read_text(encoding="utf-8")),
        _script((WEB_DIR / "mes-ui.js").read_text(encoding="utf-8")),
        _script(js),
        "</body>",
        "</html>",
        "",
    ])


if __name__ == "__main__":
    conf = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {"user": "tester@example.com", "csrf": "test"}
    origin = conf.pop("origin", "http://localhost:8010")
    sys.stdout.write(render(sys.argv[1], conf, replacements(origin)))
