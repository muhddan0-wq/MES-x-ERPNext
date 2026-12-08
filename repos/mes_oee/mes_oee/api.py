"""Whitelisted OEE API. All calculation is server-side, in ``mes_oee.engine``; callers only render.

    POST /api/method/mes_oee.api.get_oee             plant + per-workstation A/P/Q/OEE for a window
    POST /api/method/mes_oee.api.get_workstation_oee one workstation, with each day's engine result
    POST /api/method/mes_oee.api.get_oee_board       get_oee + per-hour (or per-day) series and current state

The AppSmith MES widgets may only call ``/api/method/mes_[a-z_]+``, so they reach ``get_oee``
through the API Server Script ``mes_oee_dashboard`` and ``get_oee_board`` through ``mes_oee_board``
(see ``mes_oee/install.py``).

All ratios are fractions (0.873 = 87.3 %). ``None`` means "cannot be calculated" (e.g. no
ideal cycle time, no planned time); the reason is in ``issues``. Values are never capped.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import frappe
from frappe.utils import cint, getdate, now_datetime

from . import __version__
from .board import compute_board
from .plant import REJECT_DEFECTS, REJECT_PROCESS_LOSS, compute_oee, reject_source, rejects_from_defects

MAX_DAYS = 31
READ_DOCTYPES = ("Workstation", "Job Card", "Downtime Entry")

CLOCK_HOOK = "mes_oee_clock"
DEFECT_DT = "MES Defect Report"

DEFINITIONS = {
    "availability": "Operating time / planned production time. Planned production time = the "
                    "workstation's working hours minus breaks between them and planned downtime.",
    "performance": "Ideal cycle time x units made / operating time (ideal cycle time from OEE Cycle "
                   "Standard, else the BOM operation time on the Job Card).",
    "quality": "Good units / total units (good = Job Card completed qty; total = good + rejected).",
    "oee": "Availability x Performance x Quality.",
}
QUALITY_DEFINITIONS = {
    REJECT_DEFECTS: "Good units / total units (good = Job Card completed qty; rejected = qty_affected of MES Defect "
                    "Reports on the Job Card's product that a supervisor confirmed (Accepted, Rework Required or "
                    "Resolved) with disposition Scrap or Rework; total = good + rejected).",
    REJECT_PROCESS_LOSS: "Good units / total units (good = Job Card completed qty; total = completed + Job Card "
                         "process loss).",
}


# --------------------------------------------------------------------------- arguments
def _now() -> datetime:
    """The clock the OEE window follows: the real clock. A test environment may supply its own clock by registering
    the Frappe hook ``mes_oee_clock`` (dotted path to a function returning a datetime, or None to fall back to the
    real clock); the simulator app does this so the window follows simulated time. mes_oee itself knows no such app."""
    for path in reversed(frappe.get_hooks(CLOCK_HOOK) or []):
        try:
            t = frappe.get_attr(path)()
        except Exception:
            t = None
        if t:
            return t.replace(microsecond=0)
    return now_datetime().replace(microsecond=0)


def _window(from_date=None, to_date=None, days=None) -> tuple[date, date]:
    today = getdate(_now())
    if from_date or to_date:
        d0 = getdate(from_date or to_date)
        d1 = getdate(to_date or from_date)
    else:
        n = max(cint(days) or 1, 1)
        d0, d1 = today - timedelta(days=n - 1), today
    if d1 < d0:
        frappe.throw("to_date is before from_date")
    if (d1 - d0).days + 1 > MAX_DAYS:
        frappe.throw(f"The window is limited to {MAX_DAYS} days")
    return d0, d1


def _names(value) -> list[str] | None:
    if value in (None, "", []):
        return None
    if isinstance(value, str):
        value = value.strip()
        if value.startswith("["):
            value = json.loads(value)
        else:
            value = [v.strip() for v in value.split(",")]
    return [v for v in value if v] or None


def _check_permissions() -> None:
    for dt in READ_DOCTYPES:
        frappe.has_permission(dt, "read", throw=True)


# --------------------------------------------------------------------------- reads
def _settings() -> dict:
    if not frappe.db.exists("DocType", "OEE Settings"):
        return {}
    doc = frappe.get_cached_doc("OEE Settings")
    return {k: doc.get(k) for k in ("default_shift_start", "default_shift_end", "use_bom_operation_time",
                                    "unknown_time_is_loss", "target_oee", "target_availability",
                                    "target_performance", "target_quality", "reject_source")}


def load_inputs(d0: date, d1: date, as_of: datetime, only: list[str] | None) -> dict:
    """Read everything the calculation needs in a handful of queries.

    Time logs are read for the window only, but each row also carries its Job Card's whole time-log span
    (``jc_first`` / ``jc_last``), so a Job Card that runs over several days puts its rejects in the same place
    whichever window is asked for (2026-12-08; before, each window put them at its own last log)."""
    lo = datetime.combine(d0, datetime.min.time()) - timedelta(days=1)
    hi = datetime.combine(d1, datetime.min.time()) + timedelta(days=2)   # night shifts end next day
    ws_filter = {"name": ["in", only]} if only else {}
    workstations = frappe.get_all("Workstation", filters=ws_filter, fields=["name", "holiday_list"])
    names = [w["name"] for w in workstations]

    enabled = ", wh.enabled" if frappe.db.has_column("Workstation Working Hour", "enabled") else ""
    working_hours = frappe.db.sql(
        f"""select wh.parent, wh.start_time, wh.end_time{enabled}
            from `tabWorkstation Working Hour` wh
            where wh.parenttype = 'Workstation' and wh.parent in %(names)s
            order by wh.parent, wh.idx""",
        {"names": tuple(names) or ("",)}, as_dict=True)

    lists = sorted({w["holiday_list"] for w in workstations if w.get("holiday_list")})
    holidays: dict[str, set] = {}
    if lists:
        for h in frappe.db.sql(
                """select parent, holiday_date from `tabHoliday`
                   where parent in %(lists)s and holiday_date between %(d0)s and %(d1)s""",
                {"lists": tuple(lists), "d0": d0, "d1": d1}, as_dict=True):
            holidays.setdefault(h["parent"], set()).add(getdate(h["holiday_date"]))

    ws_cond = "and jc.workstation in %(names)s" if only else ""
    # routing time per unit (plant.job_card_ideal_s): the Work Order Operation's minutes and the quantity they are for,
    # as ERPNext's get_operation_qty (output_qty when semi-finished goods are tracked, else the Work Order quantity)
    op_qty = "wo.qty"
    if frappe.db.has_column("Work Order", "track_semi_finished_goods") and             frappe.db.has_column("Work Order Operation", "output_qty"):
        op_qty = "case when wo.track_semi_finished_goods = 1 and woo.output_qty > 0 then woo.output_qty else wo.qty end"
    logs = frappe.db.sql(
        f"""select jc.name as job_card, jc.workstation, jc.production_item as item_code, jc.work_order,
                   jc.time_required, jc.for_quantity, jc.process_loss_qty,
                   tl.name as log, tl.from_time, tl.to_time, tl.completed_qty,
                   (select min(t2.from_time) from `tabJob Card Time Log` t2
                     where t2.parent = jc.name and t2.parenttype = 'Job Card') as jc_first,
                   (select max(coalesce(t2.to_time, %(as_of)s)) from `tabJob Card Time Log` t2
                     where t2.parent = jc.name and t2.parenttype = 'Job Card'
                       and t2.from_time is not null) as jc_last,
                   woo.time_in_mins as op_time_mins, {op_qty} as op_qty
            from `tabJob Card Time Log` tl
            join `tabJob Card` jc on jc.name = tl.parent and tl.parenttype = 'Job Card'
            left join `tabWork Order` wo on wo.name = jc.work_order
            left join `tabWork Order Operation` woo on woo.name = jc.operation_id and woo.parent = jc.work_order
            where jc.docstatus < 2
              and tl.from_time < %(hi)s
              and coalesce(tl.to_time, %(as_of)s) > %(lo)s
              {ws_cond}
            order by jc.workstation, tl.from_time""",
        {"lo": lo, "hi": hi, "as_of": as_of, "names": tuple(only or [""])}, as_dict=True)

    dt_cond = "and workstation in %(names)s" if only else ""
    downtime = frappe.db.sql(
        f"""select name, workstation, from_time, to_time, stop_reason
            from `tabDowntime Entry`
            where docstatus < 2 and workstation is not null and workstation != ''
              and from_time < %(hi)s and coalesce(to_time, %(as_of)s) > %(lo)s {dt_cond}""",
        {"lo": lo, "hi": hi, "as_of": as_of, "names": tuple(only or [""])}, as_dict=True)

    standards = frappe.get_all(
        "OEE Cycle Standard",
        filters={"workstation": ["in", only]} if only else {},
        fields=["workstation", "item_code", "ideal_cycle_time_s", "effective_from", "effective_to",
                "is_assumption", "note"])
    rules = frappe.get_all("OEE Downtime Rule", fields=["reason", "planned", "max_planned_minutes", "category"])

    settings = _settings()
    source = reject_source(settings)
    if source == REJECT_DEFECTS:
        if frappe.db.exists("DocType", DEFECT_DT):
            jcs = sorted({r["job_card"] for r in logs if r.get("job_card")})
            defects = frappe.db.sql(
                f"""select name, job_card, item_code, qty_affected, status, disposition, creation, reviewed_on
                    from `tab{DEFECT_DT}`
                    where job_card in %(jcs)s""", {"jcs": tuple(jcs) or ("",)}, as_dict=True) if jcs else []
            logs = rejects_from_defects(logs, defects)
        else:
            source = REJECT_PROCESS_LOSS            # no MES schema on this site: ERPNext's own figure
    settings["reject_source"] = source

    return {"workstations": workstations, "working_hours": working_hours, "holidays": holidays,
            "logs": logs, "downtime": downtime, "settings": settings,
            "standards": standards, "rules": rules}


def _definitions(settings: dict) -> dict:
    return dict(DEFINITIONS, quality=QUALITY_DEFINITIONS[reject_source(settings)])


def _calculate(d0: date, d1: date, only: list[str] | None, include_days: bool) -> dict:
    as_of = _now()
    data = load_inputs(d0, d1, as_of, only)
    out = compute_oee(from_date=d0, to_date=d1, as_of=as_of, include_days=include_days, **data)
    out["engine_version"] = __version__
    out["definitions"] = _definitions(data["settings"])
    out["reject_source"] = data["settings"]["reject_source"]
    return out


# --------------------------------------------------------------------------- endpoints
@frappe.whitelist()
def get_oee(from_date=None, to_date=None, days=None, workstations=None, **_ignored):
    """Plant-level and per-workstation A/P/Q/OEE for [from_date, to_date] (inclusive).

    Without dates, ``days`` (default 1) means the last N days up to now. ``workstations`` is an
    optional list (JSON array or comma-separated). Extra keys (e.g. ``operator`` sent by the
    AppSmith widgets) are ignored.
    """
    _check_permissions()
    d0, d1 = _window(from_date, to_date, days)
    return _calculate(d0, d1, _names(workstations), include_days=False)


@frappe.whitelist()
def get_workstation_oee(workstation, from_date=None, to_date=None, days=None, **_ignored):
    """One workstation, with each day's full engine result (timeline segments, cycle times, issues)."""
    _check_permissions()
    if not workstation:
        frappe.throw("workstation is required")
    d0, d1 = _window(from_date, to_date, days)
    out = _calculate(d0, d1, [workstation], include_days=True)
    out["station"] = out["stations"][0] if out["stations"] else None
    return out


def _job_cards(logs: list[dict]) -> dict[str, dict]:
    names = sorted({r["job_card"] for r in logs if r.get("job_card")})
    if not names:
        return {}
    rows = frappe.get_all("Job Card", filters={"name": ["in", names]},
                          fields=["name", "work_order", "operation", "for_quantity", "total_completed_qty", "status"])
    return {r["name"]: r for r in rows}


@frappe.whitelist()
def get_oee_board(from_date=None, to_date=None, days=None, workstations=None, **_ignored):
    """Read-only: ``get_oee`` for the window, plus for each workstation and the plant a ``series`` (one
    engine run per clock hour of the shift for a one-day window, per day otherwise) and each workstation's
    ``current`` state from its Job Card time logs and Downtime Entries. No new formula (see board.py)."""
    _check_permissions()
    d0, d1 = _window(from_date, to_date, days)
    only = _names(workstations)
    as_of = _now()
    data = load_inputs(d0, d1, as_of, only)
    out = compute_board(from_date=d0, to_date=d1, as_of=as_of, jobs=_job_cards(data["logs"]), **data)
    out["engine_version"] = __version__
    out["definitions"] = _definitions(data["settings"])
    out["reject_source"] = data["settings"]["reject_source"]
    return out
