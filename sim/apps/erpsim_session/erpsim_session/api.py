"""Whitelisted session API on the erpsim site: POST /api/method/erpsim_session.api.<method>.

Auth: `Authorization: token KEY:SECRET` of the sim API user (appsmith-mes-sim@local.test) or any user with
System Manager / Simulation Manager. Every call first checks that the site is the simulation site.

  options()                                         Workstations and eligible Work Orders on this site
  create(work_orders, workstations=None, time_speed=60, sim_start_time=None, title=None)   -> IDLE
  start(session)      IDLE -> STARTING -> RUNNING   (claims the environment lock)
  pause(session)      RUNNING -> PAUSED
  resume(session)     PAUSED -> RUNNING
  stop(session, reason=None)   STARTING|RUNNING|PAUSED -> STOPPING -> COMPLETED
  status(session=None)          environment state, active session, or one session in full
  tick(session)                 persist the running simulation clock
  set_speed(session, time_speed)   change the speed (IDLE, RUNNING, PAUSED); the elapsed time is kept
  reset(session, force=0)       -> RESETTING (force=1 stops an active session first); the restore itself
                                runs on the host: python sim/simsession.py reset
  mark_error(session, reason)   -> ERROR

Machine state engine (Phase 4). Machines are the session's Workstations; `session` defaults to the active one.
  machine_catalogue()           states, allowed transitions with their causes, labels, mes_oee mapping
  machine_states(session=None)  current state of every machine (from the event table), allowed next moves
  machine_history(session=None, workstation=None, limit=200, after_seq=None)   events in order
  machine_transition(session, workstation, to_state, cause, event_id=None, source="MANUAL", note=None,
                     at_sim_seconds=None, work_order=None)
                                one validated state change; only while the session is RUNNING; a repeated
                                event_id returns the original event with duplicate=true and changes nothing
  machine_oee_events(session=None, workstation=None, setup_allowance_minutes=30)
                                the history as mes_oee MachineEvent / DowntimeRule fields
  A breakdown episode that closes (REPAIRING -> RUNNING / IDLE) writes a standard ERPNext Downtime Entry (Phase 5).

Manufacturing workflow engine (Phase 5). `session` defaults to the active one; `operation` is a row number or name.
  workflow_catalogue()          steps (with the brief's 10 items), stages, machine actions
  workflow_status(session=None, work_order=None)
                                every Work Order's stage, operations, quantities and next step, next to ERPNext's
                                Work Order, Job Cards and Stock Entries
  workflow_step(work_order, step, session=None, operation=None, qty=None, rejected_qty=None, cycle=None,
                event_id=None, source=None, note=None, at_sim_seconds=None)
                                one validated step: load, check_materials, transfer_materials, start_operation,
                                produce, complete_operation, manufacture, complete_work_order. Only while RUNNING;
                                a repeated event id returns the original with duplicate=true and changes nothing
  workflow_run(work_order, session=None, cycles=1, rejects=None, until=None)
                                the remaining steps, deterministically (rejects: {"<op row>": units})
  workflow_machine(work_order, operation, action, session=None, cause=None, n=None, event_id=None, note=None)
                                breakdown / repair_start / repair_complete / quality_hold / quality_release /
                                starve / material_available / block / unblock on the operation's machine
  workflow_history(session=None, work_order=None, limit=500, after_seq=None)

MES-facing read API (Phase 6). Read-only; see mes.py.
  environment()                 simulation mode, environment lock holder, API version (the MES mode selector)
  list_sessions(status=None, limit=50)
                                sessions newest first; status must be one of the 8 states, limit 1..200
  events(session=None, machine_after_seq=None, workflow_after_seq=None, limit=200)
                                one chronological feed (kind = machine | workflow) with a cursor per table
  dashboard(session=None)       environment, session, machines, production progress and the latest events
                                in one call; `revision` changes whenever the session generates an event

Live factory monitoring (Phase 8). Read-only; see mes.py.
  monitor(session=None)         machines with time in each state (from the event table, in sim time),
                                breakdowns and repair progress, quantities per Work Order reconciled with ERPNext,
                                materials and shortages, `revision` and the `events` cursors to poll from

OEE and production analytics (Phase 9). Read-only; see oee.py.
  oee(session=None, workstation=None, setup_allowance_minutes=30, at_sim_seconds=None, include_segments=0)
  oee_alignment(session=None)   the sim's OEE against the MES's (same window and machines), per machine and plant
                                A/P/Q/OEE per machine and plant from the unchanged mes_oee engine, the time buckets
                                (planned, operating, losses by reason, speed, quality) reconciled, the loss Pareto,
                                units against ERPNext's Job Cards, and rule-based analytics with suggestions.
                                workflow_step / workflow_machine also take at_sim_seconds (Phase 9, same rule as
                                machine_transition), for scripted scenarios with exact times.

Time-driven production generator (Phase 10). See generator.py / generator_rules.py.
  generator_presets()           the presets (steady, good_day, breakdown_prone, material_starved, quality_problem),
                                their parameters and the defaults
  generator_preview(session=None, preset=None, seed=None, overrides=None, at_sim_seconds=None)
                                the plan the generator would make (nothing written)
  generator_start(session=None, preset=None, seed=None, overrides=None, at_sim_seconds=None, resume=0)
                                save the generator (preset, seed, overrides, input snapshot) on the session; the
                                session's Work Orders must be untouched and its machines IDLE
  generator_tick(session=None, max_events=20)
                                apply the due steps in order (the host loop `simsession.py generate-watch` calls it)
  generator_stop(session=None, reason=None), generator_status(session=None)
  workflow_step also takes allow_over_speed (Phase 10: produce faster than the running time allows is refused
  without it) and idle_cause (job_complete | no_work, on complete_operation); workflow_run takes allow_over_speed.

Background execution and manual interventions (Phase 12). See runner.py and generator.py.
  runner_status()               the generator runner service's last heartbeat (the Compose service "runner" ticks
                                the active session's generator every ~2 s with no terminal open) and its age
  generator_status / generator_tick also report: epoch and replans (a manual event during a generated run re-plans
                                the rest of the run from the current state), absorbed (the events absorbed: id, what,
                                who, source, simulated second, epoch) and waiting (operations held until a person
                                brings their machine back to RUNNING).
"""
from __future__ import annotations

import frappe

from erpsim_session import generator
from erpsim_session import generator_rules
from erpsim_session import mes
from erpsim_session import oee as oee_calc
from erpsim_session import machine
from erpsim_session import machine_state as ms
from erpsim_session import session as svc
from erpsim_session import workflow
from erpsim_session import workflow_rules as wr

POST = ["POST"]
READ = ["GET", "POST"]


@frappe.whitelist(methods=READ)
def options():
    svc.authorize()
    return svc.discover()


@frappe.whitelist(methods=POST)
def create(work_orders=None, workstations=None, time_speed=60, sim_start_time=None, title=None):
    svc.authorize()
    return svc.create(work_orders, workstations, time_speed, sim_start_time, title)


@frappe.whitelist(methods=POST)
def start(session):
    svc.authorize()
    return svc.start(session)


@frappe.whitelist(methods=POST)
def pause(session):
    svc.authorize()
    return svc.pause(session)


@frappe.whitelist(methods=POST)
def resume(session):
    svc.authorize()
    return svc.resume(session)


@frappe.whitelist(methods=POST)
def stop(session, reason=None):
    svc.authorize()
    return svc.stop(session, reason)


@frappe.whitelist(methods=READ)
def status(session=None):
    svc.authorize()
    return svc.status(session)


@frappe.whitelist(methods=POST)
def tick(session):
    svc.authorize()
    return svc.tick(session)


@frappe.whitelist(methods=POST)
def set_speed(session, time_speed):
    svc.authorize()
    return svc.set_speed(session, time_speed)


@frappe.whitelist(methods=POST)
def reset(session, force=0):
    svc.authorize()
    return svc.request_reset(session, force)


@frappe.whitelist(methods=POST)
def mark_error(session, reason=None):
    svc.authorize()
    return svc.mark_error(session, reason)


# --------------------------------------------------------------------------------------------------
# Machine state engine (Phase 4)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def machine_catalogue():
    svc.authorize()
    return ms.catalogue()


@frappe.whitelist(methods=READ)
def machine_states(session=None):
    svc.authorize()
    return machine.machine_states(session)


@frappe.whitelist(methods=READ)
def machine_history(session=None, workstation=None, limit=200, after_seq=None):
    svc.authorize()
    return machine.machine_history(session, workstation, limit, after_seq)


@frappe.whitelist(methods=POST)
def machine_transition(session=None, workstation=None, to_state=None, cause=None, event_id=None, source=None,
                       note=None, at_sim_seconds=None, work_order=None):
    svc.authorize()
    return machine.transition(session, workstation, to_state, cause, event_id=event_id, source=source,
                              note=note, at_sim_seconds=at_sim_seconds, work_order=work_order)


@frappe.whitelist(methods=READ)
def machine_oee_events(session=None, workstation=None, setup_allowance_minutes=ms.DEFAULT_SETUP_ALLOWANCE_MIN):
    svc.authorize()
    return machine.oee_events(session, workstation, setup_allowance_minutes)


# --------------------------------------------------------------------------------------------------
# Manufacturing workflow engine (Phase 5)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def workflow_catalogue():
    svc.authorize()
    return wr.catalogue()


@frappe.whitelist(methods=READ)
def workflow_status(session=None, work_order=None):
    svc.authorize()
    return workflow.status(session, work_order)


@frappe.whitelist(methods=POST)
def workflow_step(work_order=None, step=None, session=None, operation=None, qty=None, rejected_qty=None, cycle=None,
                  event_id=None, source=None, note=None, at_sim_seconds=None, allow_over_speed=0, idle_cause=None):
    svc.authorize()
    return workflow.step(session, work_order, step, operation=operation, qty=qty, rejected_qty=rejected_qty,
                         cycle=cycle, event_id=event_id, source=source, note=note, at_sim_seconds=at_sim_seconds,
                         allow_over_speed=allow_over_speed, idle_cause=idle_cause)


@frappe.whitelist(methods=POST)
def workflow_run(work_order=None, session=None, cycles=1, rejects=None, until=None, allow_over_speed=0):
    svc.authorize()
    return workflow.run(session, work_order, cycles=cycles, rejects=rejects, until=until,
                        allow_over_speed=allow_over_speed)


@frappe.whitelist(methods=POST)
def workflow_machine(work_order=None, operation=None, action=None, session=None, cause=None, n=None, event_id=None,
                     note=None, at_sim_seconds=None):
    svc.authorize()
    return workflow.machine_action(session, work_order, operation, action, cause=cause, n=n, event_id=event_id,
                                   note=note, at_sim_seconds=at_sim_seconds)


@frappe.whitelist(methods=READ)
def workflow_history(session=None, work_order=None, limit=500, after_seq=None):
    svc.authorize()
    return workflow.history(session, work_order, limit, after_seq)


# --------------------------------------------------------------------------------------------------
# MES-facing read API (Phase 6)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def environment():
    svc.authorize()
    return mes.environment()


@frappe.whitelist(methods=READ)
def list_sessions(status=None, limit=None):
    svc.authorize()
    return mes.list_sessions(status, limit)


@frappe.whitelist(methods=READ)
def events(session=None, machine_after_seq=None, workflow_after_seq=None, limit=None):
    svc.authorize()
    return mes.events(session, machine_after_seq, workflow_after_seq, limit)


@frappe.whitelist(methods=READ)
def dashboard(session=None):
    svc.authorize()
    return mes.dashboard(session)


# --------------------------------------------------------------------------------------------------
# Live factory monitoring (Phase 8)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def monitor(session=None):
    svc.authorize()
    return mes.monitor(session)


# --------------------------------------------------------------------------------------------------
# OEE and production analytics (Phase 9)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def oee(session=None, workstation=None, setup_allowance_minutes=ms.DEFAULT_SETUP_ALLOWANCE_MIN, at_sim_seconds=None,
        include_segments=0):
    svc.authorize()
    return oee_calc.oee(session, workstation, setup_allowance_minutes, at_sim_seconds, include_segments)


@frappe.whitelist(methods=READ)
def oee_alignment(session=None):
    """2026-12-08: the sim's OEE against the MES's (mes_oee.plant.compute_oee on ERPNext documents) for the session's
    window and machines; match False when A/P/Q/OEE differ by more than 0.5 points or Performance is above 100 %."""
    svc.authorize()
    return oee_calc.alignment(session)


# --------------------------------------------------------------------------------------------------
# Time-driven production generator (Phase 10)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def generator_presets():
    svc.authorize()
    return generator_rules.presets()


@frappe.whitelist(methods=READ)
def generator_preview(session=None, preset=None, seed=None, overrides=None, at_sim_seconds=None):
    svc.authorize()
    return generator.preview(session, preset, seed, overrides, at_sim_seconds)


@frappe.whitelist(methods=POST)
def generator_start(session=None, preset=None, seed=None, overrides=None, at_sim_seconds=None, resume=0):
    svc.authorize()
    return generator.start(session, preset, seed, overrides, at_sim_seconds, resume)


@frappe.whitelist(methods=POST)
def generator_tick(session=None, max_events=20):
    svc.authorize()
    return generator.tick(session, max_events)


@frappe.whitelist(methods=POST)
def generator_stop(session=None, reason=None):
    svc.authorize()
    return generator.stop(session, reason)


@frappe.whitelist(methods=READ)
def generator_status(session=None):
    svc.authorize()
    return generator.status(session)


# --------------------------------------------------------------------------------------------------
# Background execution (Phase 12)
# --------------------------------------------------------------------------------------------------
@frappe.whitelist(methods=READ)
def runner_status():
    svc.authorize()
    return {"runner": generator.runner_heartbeat()}
