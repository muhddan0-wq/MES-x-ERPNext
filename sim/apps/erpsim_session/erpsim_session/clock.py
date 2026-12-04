"""The simulated 'now' of the sim environment, for other apps on the sim site (mes_oee's OEE window).

The sim runs at a time speed (60x by default), so its job-card time logs are stamped with simulated time,
which runs ahead of the real clock. An app that reads the real clock would count only the part of the day
that has passed in real time. `sim_now()` returns the simulated time instead.

Returns None when no session holds the environment, or the holder has not started its clock yet; callers then
fall back to the real clock. A stopped or failed session keeps its frozen simulated time (the clock does not run).
"""
from __future__ import annotations

import datetime as dt

from frappe.utils import now_datetime

from erpsim_session import machine
from erpsim_session.guard import environment_key
from erpsim_session.session import _holder


def sim_now() -> dt.datetime | None:
    holder = _holder(environment_key())
    if not holder:
        return None
    row = machine._session_row(holder.name, lock=False)
    if not row.get("sim_start_time"):
        return None
    elapsed = machine._now_elapsed(row, now_datetime())
    return machine._sim_dt(row, elapsed)
