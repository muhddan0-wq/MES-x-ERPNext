"""Add the Simulation Centre page (Phase 7) to the AppSmith export.

    python3 appsmith/tools/add_simulation_centre.py appsmith/app/MES_TEST.json

Adds, in the export's compact form:
  * datasource "ErpSim": REST API http://host.docker.internal:8010 (the simulation site). Its Authorization
    header is a PLACEHOLDER: set the sim API key and secret in AppSmith (Datasources -> ErpSim). Never commit
    a real key (the same rule as the ERPNext datasource).
  * action "ErpSim" on the page: POST {{this.params.path}} with {{this.params.body}}, like the ERPNext "Erp" query.
  * page "Simulation Centre" (slug simulation-centre), with one custom widget. Its onCall only lets through
    /api/method/erpsim_session.api.<method>, so the page cannot reach the ERPNext MES methods or anything else.
    The widget source is the shared MES bridge (copied from the Plant Dashboard widget) plus
    simulation_centre.js and simulation_centre.css.

Idempotent: a re-run replaces the page, its action and the datasource with the current sources.
Run it after any change to simulation_centre.js or .css.
"""

import copy
import json
import os
import re
import secrets
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = "Simulation Centre"
SLUG = "simulation-centre"
DS_NAME = "ErpSim"
SIM_URL = "http://host.docker.internal:8010"
PLACEHOLDER = "token <ERPSIM_API_KEY>:<ERPSIM_API_SECRET>"
COMMON_START, COMMON_END = "// ---- MES common", "// ---- end MES common ----\n"
ONCALL = (
    "{{ (function (rid, p, b) { if (!/^\\/api\\/method\\/erpsim_session\\.api\\.[a-z_]+$/.test(p)) { "
    "storeValue('mesResp_' + rid, { ok: false, data: null, msg: 'Blocked: only Simulation Centre API methods may be called' }, false); return; } "
    "return ErpSim.run({ path: p, body: b }).then(function (d) { storeValue('mesResp_' + rid, { ok: true, data: d }, false); }) "
    ".catch(function (e) { storeValue('mesResp_' + rid, { ok: false, data: ErpSim.data, status: ErpSim.responseMeta && "
    "ErpSim.responseMeta.statusCode, msg: e && e.message }, false); }); })(id, path, body) }}"
)


def hexid(n=24):
    return secrets.token_hex(n // 2)


def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


def common_block(plant_js: str) -> str:
    i = plant_js.find(COMMON_START)
    j = plant_js.find(COMMON_END, i)
    if i < 0 or j < 0:
        raise SystemExit("MES common block not found in the Plant Dashboard widget")
    return plant_js[i:j + len(COMMON_END)]


def renumber_widgets(node):
    if isinstance(node, dict):
        if "widgetId" in node and node.get("widgetId") not in ("0", None):
            node["widgetId"] = hexid(10)
        for v in node.values():
            renumber_widgets(v)
    elif isinstance(node, list):
        for v in node:
            renumber_widgets(v)


def main(path):
    with open(path, encoding="utf-8") as fh:
        exp = json.load(fh)

    # Idempotent: drop an earlier copy of the page, its action and the datasource.
    exp["pageList"] = [p for p in exp["pageList"] if p["unpublishedPage"]["name"] != PAGE]
    exp["actionList"] = [a for a in exp["actionList"] if a["unpublishedAction"].get("pageId") != PAGE]
    exp["datasourceList"] = [d for d in exp["datasourceList"] if d["name"] != DS_NAME]

    plant = next(p for p in exp["pageList"] if p["unpublishedPage"]["name"] == "Plant Dashboard")
    plant_widget = plant["unpublishedPage"]["layouts"][0]["dsl"]["children"][0]
    js = common_block(plant_widget["srcDoc"]["js"]) + "\n" + read("simulation_centre.js")
    css = read("simulation_centre.css")
    html = "<div id=\"app\"></div>\n"

    # Datasource: a copy of the ERPNext one, pointed at the sim.
    erp_ds = next(d for d in exp["datasourceList"] if d["name"] == "ERPNext")
    ds = copy.deepcopy(erp_ds)
    ds["name"] = DS_NAME
    ds["datasourceConfiguration"]["url"] = SIM_URL
    ds["datasourceConfiguration"]["headers"] = [{"key": "Authorization", "value": PLACEHOLDER}]
    ds["gitSyncId"] = hexid(10)
    exp["datasourceList"].append(ds)

    # Page: a copy of the Plant Dashboard page (same shell, same single custom widget), with its own source.
    page = copy.deepcopy(plant)
    for key in ("unpublishedPage", "publishedPage"):
        page[key]["name"] = PAGE
        page[key]["slug"] = SLUG
        for layout in page[key]["layouts"]:
            layout["id"] = hexid()
            renumber_widgets(layout["dsl"])
            for w in layout["dsl"].get("children", []):
                if w.get("type") != "CUSTOM_WIDGET":
                    continue
                w["onCall"] = ONCALL
                for src in ("srcDoc", "uncompiledSrcDoc"):
                    w[src] = {"html": html, "css": css, "js": js}
    page["gitSyncId"] = hexid(10)
    page["deleted"] = False
    exp["pageList"].append(page)

    # Action: a copy of the Plant Dashboard "Erp" query, on the sim datasource and this page.
    erp_action = next(a for a in exp["actionList"]
                      if a["unpublishedAction"]["name"] == "Erp" and a["unpublishedAction"]["pageId"] == "Plant Dashboard")
    action = copy.deepcopy(erp_action)
    for key in ("unpublishedAction", "publishedAction"):
        a = action[key]
        a["name"] = DS_NAME
        a["pageId"] = PAGE
        a["datasource"] = {"name": DS_NAME, "pluginId": "restapi-plugin", "messages": [], "isAutoGenerated": False,
                           "id": DS_NAME, "deleted": False, "policyMap": {}, "policies": [], "userPermissions": []}
    if "id" in action:
        action["id"] = hexid()
    exp["actionList"].append(action)

    with open(path, "w", encoding="utf-8") as fh:
        json.dump(exp, fh, separators=(",", ":"), ensure_ascii=False)
    print(f"added page {PAGE!r} (slug {SLUG}), datasource {DS_NAME} -> {SIM_URL}, action {DS_NAME}, to {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "app", "MES_TEST.json"))
