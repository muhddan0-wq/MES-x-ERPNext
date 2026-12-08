"""The plant's working calendar on the sim site, read exactly as mes_oee reads it (2026-12-08).

Two users:
  * the generator (generator._build): working periods in session seconds, so machines run only in working time
    (calendar_rules);
  * the sim console's OEE (oee.oee): the same day shifts and breaks the MES's mes_oee measures against, so the sim's
    figure and the MES's are computed over the same planned time.

Source, as mes_oee.api.load_inputs / mes_oee.plant.compute_oee: Workstation Working Hours (gaps between rows are
breaks), else OEE Settings' default shift; days in the Workstation's Holiday List are not working days. The shift of a
day comes from mes_oee.plant.shift_for_day itself, so the two can never drift apart.
"""
from __future__ import annotations

import datetime as dt

import frappe
from frappe.utils import get_datetime, getdate

from erpsim_session import calendar_rules as cr


def _plant():
    from mes_oee import plant                          # importable on the sim bench (vendored, unchanged)
    return plant


def _rows(workstations: list[str]) -> tuple[dict, dict, tuple | None]:
    """(working-hour rows per workstation, holiday list per workstation, OEE Settings default shift or None)."""
    plant = _plant()
    names = tuple(workstations) or ("",)
    enabled = ", wh.enabled" if frappe.db.has_column("Workstation Working Hour", "enabled") else ""
    hours: dict[str, list] = {ws: [] for ws in workstations}
    for r in frappe.db.sql(f"""SELECT wh.parent, wh.start_time, wh.end_time{enabled}
                               FROM `tabWorkstation Working Hour` wh
                               WHERE wh.parenttype = 'Workstation' AND wh.parent IN %(names)s
                               ORDER BY wh.parent, wh.idx""", {"names": names}, as_dict=True):
        hours.setdefault(r.parent, []).append(r)
    lists = {r.name: r.holiday_list for r in frappe.get_all("Workstation", filters={"name": ["in", list(names)]},
                                                             fields=["name", "holiday_list"])}
    default = None
    if frappe.db.exists("DocType", "OEE Settings"):
        s = frappe.get_cached_doc("OEE Settings")
        if s.get("default_shift_start") and s.get("default_shift_end"):
            default = (plant.to_time(s.default_shift_start), plant.to_time(s.default_shift_end))
    return hours, lists, default


def _holidays(lists: dict, d0: dt.date, d1: dt.date) -> dict[str, set]:
    names = sorted({v for v in lists.values() if v})
    out: dict[str, set] = {}
    if names:
        for h in frappe.db.sql("""SELECT parent, holiday_date FROM `tabHoliday`
                                  WHERE parent IN %(l)s AND holiday_date BETWEEN %(d0)s AND %(d1)s""",
                               {"l": tuple(names), "d0": d0, "d1": d1}, as_dict=True):
            out.setdefault(h.parent, set()).add(getdate(h.holiday_date))
    return out


def day_shifts(workstations: list[str], d0: dt.date, d1: dt.date) -> dict[str, list[tuple] | None]:
    """{workstation: [(shift start, shift end, breaks), ...] per working day in [d0, d1]}, or None for a workstation
    with no working hours and no default shift (mes_oee cannot measure it; the sim then runs it continuously)."""
    plant = _plant()
    hours, lists, default = _rows(workstations)
    hol = _holidays(lists, d0, d1)
    out: dict[str, list[tuple] | None] = {}
    for ws in workstations:
        days = []
        known = False
        for day in plant.days_between(d0, d1):
            sh = plant.shift_for_day(day, hours.get(ws) or [], default)
            if sh is None:
                continue
            known = True
            if day in hol.get(lists.get(ws) or "", set()):
                continue
            days.append((sh.start, sh.end, list(sh.breaks)))
        out[ws] = days if known else None
    return out


def generator_calendar(workstations: list[str], origin) -> dict | None:
    """The generator's calendar (calendar_rules JSON) from the session's simulation start, HORIZON_DAYS ahead.
    None when no workstation has working hours (the run is continuous, as before)."""
    origin = get_datetime(origin)
    d0 = origin.date() - dt.timedelta(days=1)               # a night shift that started the day before
    d1 = origin.date() + dt.timedelta(days=cr.HORIZON_DAYS)
    per_ws = {}
    for ws, shifts in day_shifts(list(workstations), d0, d1).items():
        if shifts is None:
            continue
        periods = cr.periods_from_shifts(shifts, origin)
        if periods:
            per_ws[ws] = periods
    return cr.to_json(origin, per_ws) if per_ws else None
