"""The simulated 'now' of the sim environment, for other apps on the sim site (mes_oee's OEE window).

The sim runs at a time speed (60x by default), so its job-card time logs are stamped with simulated time,
which runs ahead of the real clock. An app that reads the real clock would count only the part of the day
that has passed in real time. `sim_now()` returns the simulated time instead.

While a session holds the environment, its running simulated time. When none does (2026-12-08): the last simulated
time anything happened in the session that ran last (last_activity), so the MES's "Today" is the day the simulator
last produced, instead of the real date (whose data the simulator did not make) or the idle days a fast clock runs on
after the work is done. None when no session has run yet (after a reset), or
the holder has not started its clock; callers then fall back to the real clock.
"""
from __future__ import annotations

import datetime as dt

import frappe
from frappe.utils import get_datetime, now_datetime

from erpsim_session import machine
from erpsim_session.guard import environment_key
from erpsim_session.session import _holder


def sim_now() -> dt.datetime | None:
    holder = _holder(environment_key())
    if not holder:
        return last_activity()
    row = machine._session_row(holder.name, lock=False)
    if not row.get("sim_start_time"):
        return None
    elapsed = machine._now_elapsed(row, now_datetime())
    return machine._sim_dt(row, elapsed)


def last_activity() -> dt.datetime | None:
    """The last simulated time anything happened in the session that ran last: its last machine or workflow event,
    else its stop time. None when no session has run (after a reset)."""
    last = frappe.get_all("Simulation Session", filters={"sim_time": ["is", "set"]}, fields=["name", "sim_time"],
                          order_by="stopped_at desc, modified desc", limit=1)
    if not last:
        return None
    marks = [frappe.db.sql(f"SELECT MAX(sim_time) FROM `tab{table}` WHERE session=%s", last[0].name)[0][0]
             for table in (machine.EVENT_DT, "Simulation Workflow Event")]
    marks = [get_datetime(m) for m in marks if m]
    return max(marks) if marks else get_datetime(last[0].sim_time)
