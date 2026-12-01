"""Write the Plant Dashboard widget source into the AppSmith export.

    python3 appsmith/tools/update_plant_dashboard.py appsmith/app/MES_TEST.json

Replaces the "Plant dashboard page" section of the widget JS with plant_dashboard.js and adds
plant_dashboard_oee.css to the widget CSS, in every copy AppSmith keeps: srcDoc and
uncompiledSrcDoc, on both the unpublished (edit) and published page. Idempotent. The export is
written back in AppSmith's compact form so the diff stays small.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
JS_START, JS_END = "// ---- Plant dashboard page", "// ---- end Plant dashboard ----\n"
CSS_START, CSS_END = "/* ---- mes_oee OEE card", "/* ---- end mes_oee OEE card ---- */\n"


def splice(text, start, end, new, append_if_missing=False):
    i = text.find(start)
    if i < 0:
        if not append_if_missing:
            raise SystemExit(f"marker {start!r} not found")
        return text.rstrip("\n") + "\n" + new
    j = text.find(end, i)
    if j < 0:
        raise SystemExit(f"end marker {end!r} not found")
    return text[:i] + new + text[j + len(end):]


def main(path):
    with open(os.path.join(HERE, "plant_dashboard.js"), encoding="utf-8") as fh:
        js = fh.read()
    with open(os.path.join(HERE, "plant_dashboard_oee.css"), encoding="utf-8") as fh:
        css = fh.read()
    with open(path, encoding="utf-8") as fh:
        exp = json.load(fh)
    n = 0
    for page in exp["pageList"]:
        if page["unpublishedPage"]["name"] != "Plant Dashboard":
            continue
        for key in ("unpublishedPage", "publishedPage"):
            if not page.get(key):
                continue
            for w in page[key]["layouts"][0]["dsl"].get("children", []):
                if w.get("type") != "CUSTOM_WIDGET":
                    continue
                for src in ("srcDoc", "uncompiledSrcDoc"):
                    doc = w[src]
                    doc["js"] = splice(doc["js"], JS_START, JS_END, js)
                    doc["css"] = splice(doc["css"], CSS_START, CSS_END, css, append_if_missing=True)
                    n += 1
    if n != 4:
        raise SystemExit(f"expected 4 widget copies, updated {n}")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(exp, fh, separators=(",", ":"), ensure_ascii=False)
    print(f"updated {n} copies of the Plant Dashboard widget in {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "app", "MES_TEST.json"))
