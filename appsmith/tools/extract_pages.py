#!/usr/bin/env python3
"""Extract every MES page's widget (HTML / CSS / JS) from the AppSmith export into the mes_web Frappe app.

The AppSmith export (appsmith/app/MES_TEST.json) stays the one source of truth for each page's code: AppSmith keeps
importing it (the fallback), and this script writes the same bytes into repos/mes_web/mes_web/pages/, where the
lightweight web MES (served by ERPNext itself at /mes/<page>) reads them. Never edit the extracted files by hand.

    python appsmith/tools/extract_pages.py            write repos/mes_web/mes_web/pages/
    python appsmith/tools/extract_pages.py --check    exit 1 when the extracted files are not what the export holds

Written per page: <slug>.html, <slug>.css, <slug>.js. And pages.json: the page list (name, slug, the widget's events,
whether its onCall handler has the mes_ allowlist, whether the page had AppSmith's camera scanner) plus the export's
sha256, so a stale extraction is easy to spot.
"""
import hashlib
import json
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
EXPORT = REPO / "appsmith" / "app" / "MES_TEST.json"
OUT = REPO / "repos" / "mes_web" / "mes_web" / "pages"


def widgets(dsl):
    for c in dsl.get("children") or []:
        yield c
        yield from widgets(c)


def extract(export_path=EXPORT):
    raw = export_path.read_bytes()
    exp = json.loads(raw)
    files, pages = {}, []
    for p in exp["pageList"]:
        u = p["unpublishedPage"]
        published = (p.get("publishedPage") or {}).get("layouts") or []
        if published and published[0].get("dsl") != u["layouts"][0]["dsl"]:
            # AppSmith serves the published page; the export must hold the same thing in both, or we would
            # serve something the AppSmith users do not see.
            raise SystemExit(f"{u['name']}: published and unpublished page differ in the export; publish in AppSmith first")
        ws = list(widgets(u["layouts"][0]["dsl"]))
        custom = [w for w in ws if w.get("type") == "CUSTOM_WIDGET"]
        if len(custom) != 1:
            raise SystemExit(f"{u['name']}: expected exactly one CUSTOM_WIDGET, found {len(custom)}")
        w = custom[0]
        other = sorted({x.get("type") for x in ws if x.get("type") not in ("CUSTOM_WIDGET", "CANVAS_WIDGET")})
        if other not in ([], ["CODE_SCANNER_WIDGET"]):
            raise SystemExit(f"{u['name']}: AppSmith widgets the web MES does not provide: {other}")
        slug = u.get("slug") or re.sub(r"[^a-z0-9]+", "-", u["name"].lower()).strip("-")
        src = w["srcDoc"]
        for ext in ("html", "css", "js"):
            files[f"{slug}.{ext}"] = src.get(ext, "")
        pages.append({
            "name": u["name"],
            "slug": slug,
            "events": list(w.get("events") or []),
            "call_allowlist": "mes_[a-z_]+$" in (w.get("onCall") or ""),
            "camera": "CODE_SCANNER_WIDGET" in other,
            "default": bool(u.get("isDefault")),
        })
    manifest = {
        "generated_by": "appsmith/tools/extract_pages.py (do not edit)",
        "export": "appsmith/app/MES_TEST.json",
        "export_sha256": hashlib.sha256(raw).hexdigest(),
        "pages": pages,
    }
    files["pages.json"] = json.dumps(manifest, indent=1, ensure_ascii=False) + "\n"
    return files


def main(argv):
    check = "--check" in argv
    files = extract()
    stale = []
    for name, text in files.items():
        path = OUT / name
        have = path.read_text(encoding="utf-8") if path.exists() else None
        if have != text:
            stale.append(name)
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
    extra = sorted(p.name for p in OUT.glob("*") if p.is_file() and p.name not in files) if OUT.exists() else []
    if check:
        if stale or extra:
            print("web MES pages are out of date with the AppSmith export: " + ", ".join(stale + extra))
            print("run: python appsmith/tools/extract_pages.py")
            return 1
        print(f"ok: {len(files) - 1} page files match {EXPORT.name}")
        return 0
    for name in extra:
        (OUT / name).unlink()
    print(f"wrote {len(stale)} of {len(files)} files to {OUT.relative_to(REPO)}" + (f"; removed {extra}" if extra else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
