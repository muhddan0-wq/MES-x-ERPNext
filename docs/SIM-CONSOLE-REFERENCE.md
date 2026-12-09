# Sim console: full reference

Every control in the sim console (http://sim.localhost:8010/sim-console): what it changes, what it does not, and its
limits. For a quick walk-through, read [SIM-CONSOLE-HOWTO.md](SIM-CONSOLE-HOWTO.md) first.

Contents:
1. [How time works](#1-how-time-works)
2. [Header](#2-header)
3. [Session card](#3-session-card)
4. [Simulation card: clock, speed, reset](#4-simulation-card-clock-speed-reset)
5. [Generator card](#5-generator-card)
6. [Production card: manual steps](#6-production-card-manual-steps)
7. [New session card](#7-new-session-card)
8. [OEE card, and the setup allowance](#8-oee-card-and-the-setup-allowance)
9. [Machines card: manual state changes](#9-machines-card-manual-state-changes)
10. [Work Orders, Breakdowns and Events cards](#10-work-orders-breakdowns-and-events-cards)
11. [What only the command line can set](#11-what-only-the-command-line-can-set)
12. [Dates, ranges, weeks and months: what is possible today](#12-dates-ranges-weeks-and-months-what-is-possible-today)
13. [How the MES (8082) sees a session](#13-how-the-mes-8082-sees-a-session)
14. [Limits at a glance](#14-limits-at-a-glance)

---

## 1. How time works

A session has its own **simulated clock**:

- **Start time.** The console's **Start** button sets it to the *real* date and time at the moment you press it. Only
  the command line can set another date (`--sim-start`, §11). The clock counts from there.
- **Speed** is simulated seconds per real second:

  | Speed | 1 real minute = | One 8 h shift takes | One 24 h day takes | One week (168 h) takes |
  |---|---|---|---|---|
  | 1× | 1 min | 8 h | 24 h | 7 days |
  | 10× | 10 min | 48 min | 2 h 24 min | 16 h 48 min |
  | 60× | 1 h | 8 min | 24 min | 2 h 48 min |
  | 120× | 2 h | 4 min | 12 min | 1 h 24 min |
  | 600× | 10 h | 48 s | 2 min 24 s | 16 min 48 s |
  | 3600× | 60 h | 8 s | 24 s | 2 min 48 s |

  The console offers these six. The API and CLI accept anything from 0.01× to 3600×.
- **The clock only moves while the session is RUNNING.** Pause freezes it; Resume continues from the same instant.
- **Speed changes nothing about the results.** The generator schedules every step at an exact simulated second, so
  the same preset and seed give the same units, stops and OEE at 10× or 3600×. Speed only changes how long you wait.
  At high speed the runner (which ticks every 2 real seconds) applies up to 50 due steps per tick, so the screen
  moves in jumps.
- **There is no shift calendar in the generator.** Once started, work runs back to back, day or night, until the
  Work Orders are finished. After that the machines go IDLE ("no work"), which counts as planned time, not a loss.
  The clock keeps running until you Pause or Stop.

## 2. Header

| Shows | Meaning |
|---|---|
| Environment / site | Always the sim (`sim.localhost`). The console refuses to run against live. |
| `live · updated hh:mm:ss` | The page reads the sim every 2 s. |
| `STALE: last good read …` | The last reads failed (sim down or restarting). Nothing is lost; check `python sim/erpsim.py status`. |
| Red notice | The last action was refused, with the reason. Refusals never change anything. |

## 3. Session card

- **Picker**: every session on the sim, shown as `ID · status · title`. Picking one only changes what you look at.
- **Status**: IDLE (created, not started) → RUNNING ⇄ PAUSED → COMPLETED (stopped). ERROR if something failed.
- **Simulation time** and **Elapsed**: the session's clock (§1).
- **Events (revision)**: the count of machine and workflow events so far.
- **Work Orders**: the ones in this session.

Only **one session can be active (running or paused) at a time**. Starting a second one is refused until the first is
stopped. A paused session still holds the sim.

## 4. Simulation card: clock, speed, reset

| Button | Allowed when | What it does |
|---|---|---|
| **Start** | IDLE | Sets the start time (real now, unless set from the CLI), puts every machine in its initial state, and starts the clock. |
| **Pause** | RUNNING | Freezes the clock and the generator. Data stays. |
| **Resume** | PAUSED | Continues from the same simulated second. |
| **Stop** | RUNNING, PAUSED | Ends the session for good (COMPLETED). Data stays, but it can never run again. |
| **Speed + Set speed** | IDLE, RUNNING, PAUSED | Changes the speed from now on. "QueryDeadlockError" means the click collided with another write: nothing changed, press it again. |
| **Reset sim** → **Confirm** | any session | Restores the whole sim to the baseline (§12 lists what is lost). Two clicks; there is no undo. |

## 5. Generator card

The generator is the automatic production: it plans the whole run up front and the runner applies each step when the
clock reaches it.

**Before it starts:**

| Control | Values | Effect |
|---|---|---|
| **Preset** | `steady`, `good_day` (default), `breakdown_prone`, `material_starved`, `quality_problem` | The kind of day (table below). |
| **Seed** | any whole number, default 1 | Picks *which* day of that kind. The same seed always gives the same plan; another seed gives a different day with the same averages. |
| **Start generator** | session RUNNING, no generator yet | Builds the plan and starts it. One generator per session; to run another preset, create a new session. |

**What each preset does** (setups and stop durations are drawn at random between the limits shown, per operation):

| Preset | Speed | Defects | Setups | Unplanned stops (per running hour) |
|---|---|---|---|---|
| `steady` | 90 % | 0 | none | none |
| `good_day` | 95 % | 1 % | every job, 10–25 min | minor breakdown 0.15, operator delay 0.1 (2–6 min) |
| `breakdown_prone` | 85 % | 2 % | every job, 15–35 min | minor breakdown 1.0, major breakdown 0.25, operator delay 0.2 |
| `material_starved` | 90 % | 1 % | every job, 10–25 min | material shortage 0.8 (10–40 min), operator delay 0.1 |
| `quality_problem` | 90 % | 12 % | every job, 10–25 min | quality hold 0.6 (10–30 min), minor breakdown 0.1 |

Defaults behind every preset: a minor breakdown waits 1–4 min for a technician and takes 3–8 min to repair; a major
breakdown waits 10–25 min and takes 20–60 min; an operator delay lasts 3–10 min; a material shortage lasts 10–30 min;
a quality hold lasts 10–25 min. "Speed" is actual ÷ ideal speed, so with no stops Performance reads exactly that.
It is never above 100 %.

**While it runs:**
- **Steps** `done / total`, **Next** (the next step and when it is due), **Plan** (start → end, units, rejects),
  **Planned stops** (counts by kind).
- **Runner line**: `alive` (ticking), `failing` (ticks failing, with the count and last error) or `silent` (the
  runner is not running: `python sim/erpsim.py runner-up`).
- **Absorbed manual events**: any manual stop you make (§9) is taken into the plan. The generator waits, then
  re-plans the rest of the run from that point.
- **Stop generator**: stops automatic production. The session and its data stay; you can carry on by hand. A
  stopped generator can be resumed from the CLI (`generate --resume`).

## 6. Production card: manual steps

One row per Work Order with its stage and its **Next** step: load, check materials, transfer materials, start
operation, produce, complete operation, manufacture, complete. Only while RUNNING.

| Control | Effect |
|---|---|
| **Next step** | Does just that one step, through ERPNext's own documents (Job Card, time log, Stock Entry). |
| **rejects** (on a produce step) | How many of that produce's units are rejected. Lowers Quality. |
| **Run to end** | Does every remaining step of the Work Order at once. It skips the "not faster than the machine" check, so Performance reads over 100 % (shown amber). Use it to finish quickly, not for realistic OEE. |
| **Check materials again** | Shown when a step is blocked by missing stock. |

Mixing manual steps with a running generator works, but the generator then re-plans around what you did.

## 7. New session card

| Control | Effect |
|---|---|
| **Title** | Free text, shown in the picker. |
| **Speed** | The starting speed (default 60×). It can be changed later. |
| **Work Order checkboxes** | Only Work Orders that can run are listed: submitted, status *Not Started* or *In Process*, with operations that a workstation on the sim can do. Once a session finishes a Work Order it is *Completed* and disappears from this list. |
| **Create** | Makes the session (IDLE). The workstations are picked automatically: every one that can run the chosen Work Orders. |

There is **no date field**: see §1 and §12.

## 8. OEE card, and the setup allowance

The card computes OEE for the selected session with the same `mes_oee` engine the MES uses:

- **Tiles**: plant OEE, Availability, Performance and Quality, each against its target (green at or above, orange
  below, amber over 100 %).
- **Window line**: the time window and how it splits: planned production time, planned stops, operating time,
  availability losses, speed loss, quality loss, units.
- **Checks**: "time buckets reconcile" (the times add up) and "units match ERPNext Job Cards".
- **Machine table**: A, P, Q and OEE per machine, planned / run time, good / rejected, the ideal cycle time and where
  it came from, and any issues.
- **Loss Pareto**, **Worst machine**, **Suggestions**: the biggest losses in minutes and OEE points.

**Setup allowance (minutes) + Recalculate.** A setup (changeover) is normal work, up to a point. The allowance is how
many minutes of each setup count as *planned* time:

- The part of a setup **up to** the allowance is a planned stop. It is taken out of planned production time and does
  not lower Availability.
- The part **beyond** the allowance is an availability loss ("excessive setup").
- 0 means every setup minute is a loss. A large value (for example 120) means setups never count against you.

Example: a 40 min setup with the allowance at 30 → 30 min planned, 10 min loss. With the allowance at 45 → 40 min
planned, no loss.

**What it influences:** only the numbers in this card, and only until you reload the page (it goes back to 30).
It changes no data and no ERPNext document. It does **not** change the generator or the MES: the MES on 8082 uses its
own rule on the sim site (OEE Downtime Rule "Excessive machine set up time", 30 min), so keep the console at 30 to
compare with the MES. **Recalculate** reruns the calculation now; the card also refreshes by itself when new events
arrive. The time beside it is when it last ran.

## 9. Machines card: manual state changes

One tile per machine:

- **State** (colour) and **cause**, time in state, current job, and any open breakdown with its waiting and
  repairing time.
- **Time bar**: running, idle, down, held.
- **Change state… + Apply** (only while RUNNING): the list offers only the moves allowed from the current state.

| From | Allowed moves (causes) |
|---|---|
| RUNNING | IDLE (no work, operator break, operator unavailable, job complete) · DOWN (fault) · SETUP · STARVED (material shortage, upstream stopped, missing component) · BLOCKED (downstream full / stopped) · QUALITY_HOLD (defect detected, inspection failed, SPC out of control) |
| IDLE | RUNNING · SETUP · DOWN · OFFLINE (shift end, planned maintenance, power off) |
| DOWN | REPAIRING (repair started) |
| REPAIRING | RUNNING or IDLE (repair complete) · DOWN (repair failed, spare part wait) |
| SETUP | RUNNING / IDLE (setup complete, cancelled) · DOWN · QUALITY_HOLD (first article failed) |
| STARVED / BLOCKED | RUNNING · IDLE · DOWN |
| QUALITY_HOLD | RUNNING / IDLE (released) · SETUP (adjustment, always a loss) · DOWN |
| OFFLINE | IDLE (power on, shift start) |

Faults are minor breakdown, major breakdown, mechanical failure, electrical failure, tool breakage and safety stop.
Setup causes are changeover, tooling change and first article check.

How states count in OEE: RUNNING is operating time. OFFLINE, IDLE with no work, and setups up to the allowance are
planned. Everything else (DOWN, REPAIRING, STARVED, BLOCKED, QUALITY_HOLD, setup beyond the allowance) is an
availability loss. A breakdown also opens a MES machine issue and an ERPNext Downtime Entry, which the MES sees.

## 10. Work Orders, Breakdowns and Events cards

- **Work Orders**: stage, progress, good / rejected, finished vs planned, a check that the sim's counts match
  ERPNext, material status (transferred, available, or what is short), and each operation with its machine.
- **Breakdowns and repairs**: every breakdown with cause, phase, waiting, repairing and total time, plus its MES issue
  and Downtime Entry.
- **Events**: the latest 150 machine and workflow events, with their simulated time.

These cards only display; there is nothing to change.

## 11. What only the command line can set

Run from the repo root (`python sim/simsession.py --help` lists everything):

| Setting | Command |
|---|---|
| Session start date and time | `python sim/simsession.py create --wo MFG-WO-… --wo … --sim-start "2026-12-03 08:00" --title "Day 1"` |
| Which workstations | `create … --ws P1-FAL-01 --ws …` (default: every one that can run the Work Orders) |
| Any speed 0.01–3600 | `create … --speed 300`, or `set-speed <session id> 300` later |
| Generator tuning | `generate --preset good_day --seed 1 --set '{"speed_factor": 0.8, "defect_rate": 0.05}'` |
| Generator start point | `generate … --at 3600` (start one simulated hour in) |
| Preview a plan without running it | `generate-preview --preset breakdown_prone --seed 3` |
| Resume a stopped generator | `generate --resume` |

The parameters `--set` accepts: `speed_factor` (0–1), `units_per_produce`, `defect_rate` (0–1), and for `setup`,
`minor_breakdown`, `major_breakdown`, `operator_delay`, `material_shortage`, `quality_hold`: `per_hour` (or
`probability` for setup) and `minutes` / `wait_minutes` / `repair_minutes` as `[low, high]`.

## 12. Dates, ranges, weeks and months: what is possible today

**One session is one continuous run from one start time.** There is no date range or calendar in the console.

- **The date.** From the console the date is today (real now). To simulate a past day, create the session from the
  CLI with `--sim-start` (that is how "Day 1 – Thu 3 Dec" was made).
- **Length.** The clock can run for days. But a run lasts only as long as its Work Orders: the sim has **15 runnable
  Work Orders, about 16 machine-hours of work**, enough for roughly one day. After that the machines sit idle.
- **No nights or weekends.** The generator does not follow shifts, so work started late runs through the night. The
  MES only counts each machine's shift hours, so production outside the shift does not show there.
- **Work Orders are used up.** A finished Work Order is Completed and cannot be simulated again until a reset.

**So a week or a month cannot be run from the console today.** It needs a sim-only "multi-day scenario" that, for
each day, creates fresh Work Orders from the BOMs, tops up stock, and runs one session from that day's shift start.
This is not built yet.

**What a reset loses:** every session, every document the runs created (Job Cards, time logs, Stock Entries,
Downtime Entries, events), Work Order progress and stock levels, and with them that day's OEE in the sim MES. It
never touches live ERPNext (8000), the live MES (8081), the code, or the baseline.

## 13. How the MES (8082) sees a session

The sim MES reads the sim's ERPNext documents, not the console:

- **Plant Dashboard → Machines** has three ranges: **Today**, **Yesterday** and **7 days** (the last seven days,
  ending today). It has no custom date picker, so a session dated further back than seven days cannot be seen there.
- The MES counts each machine's **whole shift**, so its Availability is lower than the console's: time in the shift
  with no job running counts in the MES but not in the console. Downstream operations can read Performance over
  100 %. Both are explained in [SIMULATOR-PROGRESS.md](SIMULATOR-PROGRESS.md), Phase 11.
- Its setup rule is fixed at 30 min (§8).

## 14. Limits at a glance

| Thing | Limit |
|---|---|
| Speed | 0.01×–3600× (console: 1, 10, 60, 120, 600, 3600) |
| Sessions active (running or paused) at once | 1 |
| Generators per session | 1 |
| Session date from the console | today only; any date from the CLI |
| Runnable Work Orders on the baseline | 15 (about one day of work) |
| Steps per generator plan | 20 000 |
| Runner | one tick every 2 s, up to 50 steps per tick |
| Setup allowance (console) | 0 or more minutes, view only, back to 30 on reload |
| MES date ranges | Today, Yesterday, 7 days |
