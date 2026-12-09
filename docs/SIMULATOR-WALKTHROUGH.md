# Walkthrough: watch a simulation run, update the sim ERPNext, and check the OEE

Part of the documentation set; start at [`SIMULATOR-GUIDE.md`](SIMULATOR-GUIDE.md) for the architecture, configuration,
reset and recovery, and the testing guide.

This is a step-by-step guide for the owner, as of Phase 11 (2026-12-04). It shows how to:
- see a simulated production run happen;
- see it written into the simulator's own ERPNext;
- see the OEE computed from it, and check the numbers by hand;
- see the same run in the MES Plant Dashboard of the MES copy that is connected to the simulator (section 3b).

Every step was run on 2026-12-03 and the figures below come from that run. Commands are PowerShell, run from the repo root
`C:\Users\User\OneDrive\Desktop\MESxERPNext\MES-x-ERPNext`.

## 0. What talks to what

```
 you (console buttons / CLI / scenario runner / time-driven generator)
        │  API calls, each one validated
        ▼
 erpsim_session app on the SIM ERPNext (sim.localhost, http://sim.localhost:8010)
        │  writes, through ERPNext's own methods:
        │    Job Cards (time logs, completed qty, process loss), Stock Entries,
        │    Downtime Entries, MES issues, plus machine and workflow events
        ▼
 api.oee: reads the machine events, the produce events and the Job Cards
        │  runs the unchanged mes_oee engine (calculate_oee)
        ▼
 OEE card in the sim console: A / P / Q / OEE per machine and plant, loss Pareto, suggestions
```

- Live ERPNext (port 8000) is never touched. The live MES (AppSmith on 8081) reads live ERPNext. Since Phase 11 a
  second, unchanged copy of the MES runs on **port 8082** against the simulator: its Plant Dashboard shows the
  simulated OEE, computed by mes_oee (installed on the sim) from the sim's ERPNext documents only (owner decision
  2026-12-03, docs/OEE-DASHBOARD-PLAN.md). The simulator itself has no controls in the MES.
- Production happens when something calls the API. Since Phase 10 the time-driven generator does that by itself:
  units come from the machines' running time, with setups, breakdowns, shortages and defects from a preset and a seed
  (section 3a).

## 1. Start the simulator and make sure it is empty

```powershell
python sim/erpsim.py up
```

```powershell
python sim/simsession.py status
```

If `status` shows an active session that you no longer need, wipe it. This resets the sim to its baseline; it never
touches live ERPNext.

```powershell
python sim/simsession.py reset --stop-active
```

## 2. Open the two windows you will watch

1. **Sim console:** http://sim.localhost:8010/sim-console
2. **Sim ERPNext desk** (a second tab): http://sim.localhost:8010/app/work-order

Both use the same login: user `Administrator`, with the password in `ERPSIM_ADMIN_PASSWORD` in
`F:\ERPsessions\erpsim\secrets\erpsim.env`. The password never goes in git or docs.

## 3. Run a realistic scenario and watch it happen (recommended)

The scenario runner plays one whole Work Order (MFG-WO-2026-00205, 5 × FG-RH-800, three operations on three
machines). Each step happens at an exact simulated second:
- 40 min setup;
- a breakdown: 10 min waiting for repair, then 5 min repairing;
- 15 min starved of material on the test station;
- rejects;
- machines put OFFLINE at shift end.

With the console open, run:

```powershell
python sim/simsession.py oee-scenario
```

It takes about 30 seconds. In the console you will see:
- the session appear;
- the machine tiles change colour (RUNNING, SETUP, DOWN, REPAIRING, STARVED, IDLE, OFFLINE);
- the event list fill up;
- the breakdown appear under "Breakdowns and repairs";
- the Work Order reach COMPLETED.

The session is then left **PAUSED** so you can look at it. The command also prints the OEE table:

```
  machine             A      P      Q    OEE  planned  operating  good/rej  ideal cycle
  P1-FAL-01       74.5%  80.0%  80.0%  47.7%     7051s     5251s    4/1    FG-RH-800 840s
  P1-PCK-01       54.5% 100.0%  75.0%  40.9%     1320s      720s    3/1    FG-RH-800 180s
  P1-TST-01       47.0%  90.1% 100.0%  42.4%     2266s     1066s    4/0    FG-RH-800 240s
  PLANT           66.2%  83.6%  84.6%  46.8%    10637s     7037s   11/2
  buckets reconcile: True  units vs ERPNext Job Cards: True
```

A screenshot of the console after this run is in `F:\ERPsessions\erpsim\evidence\walkthrough\scenario-console.png`.

The console may show slightly different figures, for example plant OEE 46.7 % instead of 46.8 %. The CLI measures up to the end of
the scenario, while the console measures up to the clock's "now", a few seconds later. In those seconds an idle
machine keeps losing time.

## 3a. Let the generator run production by itself (Phase 10)

The generator makes production from elapsed simulated time. A unit takes the ideal cycle time divided by the speed
factor of RUNNING time, so Performance can never go over 100 %. Setups, minor and major breakdowns, operator delays,
material shortages, quality holds and defects come from a preset. The random draws use a fixed seed, so the same
preset and seed give the same run.

| Preset | What it simulates |
|---|---|
| `steady` | no losses at all, 90 % speed (Performance reads 90 %, Availability and Quality 100 %) |
| `good_day` | setups within the 30 min allowance, a rare minor stop, 1 % defects, 95 % speed |
| `breakdown_prone` | frequent minor stops, a major breakdown now and then, 85 % speed |
| `material_starved` | frequent material shortages, 90 % speed |
| `quality_problem` | 12 % defects and quality holds, 90 % speed |

1. Check that the runner service is ticking (Phase 12). It starts with `python sim/erpsim.py up`, runs in the
   background with no terminal open, and comes back by itself after a restart:

```powershell
python sim/erpsim.py runner-status
```

   It should say running / healthy. If not, start it with `python sim/erpsim.py runner-up`. The console's Generator
   card shows the same thing as "Runner: alive, last beat … ago". (Without the runner, the older host loop
   `python sim/simsession.py generate-watch` in its own window does the same job.)

2. In the console, create a session (section 6, step 1) and **Start** it. 600× or 3600× is good for watching:
   at 3600× one real second is one simulated hour.
3. In the **Generator** card, pick a preset and a seed, then press **Start generator**. The card shows the steps done
   out of the total, the next step and its simulated time, and the planned stops. The machine tiles, the event list and
   the OEE card update as the steps arrive. If the card says "Runner: no heartbeat" or "silent", the runner is down
   (`python sim/erpsim.py runner-up`). You can close the browser: the run goes on.
4. When the card says DONE, every Work Order of the session is completed in the sim ERPNext. Check it as in section 4
   (Job Cards, Stock Entries, one Downtime Entry per breakdown) and section 5.

The same from the command line, without the console (the runner ticks it; `--watch` also ticks it from this window
and shows each step, which is safe next to the runner):

```powershell
python sim/simsession.py create --wo MFG-WO-2026-00205 --speed 3600 --title "Generator run"
```

```powershell
python sim/simsession.py start <SIM-ID>
```

```powershell
python sim/simsession.py generate --preset breakdown_prone --seed 3 --watch
```

```powershell
python sim/simsession.py oee
```

`generate-preview --preset P --seed N` shows the plan (machines, start and end of each operation, units, planned stops)
without writing anything. `generator` shows the progress, `generate-stop` stops it, and `generate-tick --max 1`
applies one step at a time.

Rules worth knowing:
- The generator starts from untouched Work Orders with every machine IDLE. Use a fresh session after a reset.
- A machine that has finished and has no more work in the session goes to **IDLE/no_work**. That is a planned stop, so
  it does not lower Availability (owner decision 2026-12-03).
- You may intervene by hand during a generated run (Phase 12): break a machine down, reject a unit, pause a
  workstation, report a material shortage, or produce / complete an operation from the console or the CLI. The
  generator **absorbs** it: it re-plans the rest of the run from where things are now, and the card counts the
  re-plans and lists the intervention under "Absorbed manual events". If you stopped a machine, its operation shows
  as **waiting** until you bring the machine back to RUNNING yourself (for a breakdown: Repair, then Repair complete);
  the generator never ends a stop it did not start. Each intervention shows in the OEE as its own loss (breakdown,
  operator, shortage, defect).
- Pausing the session pauses the generator. It continues on Resume.

## 3b. Watch the run in the MES Plant Dashboard (Phase 11)

1. Make sure the MES copy on the simulator is up:

```powershell
python sim/erpsim.py mes-status
```

   If it is not running: `python sim/erpsim.py mes-up` (about a minute until AppSmith is healthy).
2. Open **http://localhost:8082** (not 8081, which is the live MES). Sign in with `MES_ADMIN_EMAIL` /
   `MES_ADMIN_PASSWORD` from `F:\ERPsessions\erpsim\mesbox\mesbox-sim.env` (outside git; never paste it anywhere).
3. Open the **MES** app → **Plant Dashboard**. The plant view is the one you know. Click **Machines** in its header.
4. The machine view has one tile per workstation:
   - the header is the machine's name and how long it has been in its state, coloured by the state the MES knows from
     ERPNext (running green, idle blue, stopped red / orange, no data grey);
   - the ring is OEE (pick A, P or Q in the top bar), coloured against the target: green at or above, orange within
     15 points, red below; **amber "check data"** when a figure is over 100 % (the engine never caps it);
   - the big number is the good parts, then the A · P · Q line, the current job and parts per hour across the shift.
   Choose **Today**, **Yesterday** or **7 days**; filter one machine; ⛶ for full screen.
5. Click a tile for the detail: A / P / Q rings around the OEE, good quantity and scrap per hour, downtime by reason,
   Availability, Performance and OEE per hour with the target line, and the data checks. **←** goes back.

What to expect from a generated run (checked by `python sim/simsession.py mes-oee-test`):
- The MES figures equal mes_oee's `get_oee` on the sim for the same day.
- On the first machine of a Work Order the MES and the sim console agree exactly on running time, units,
  Performance, Quality, every stop group and the planned setup.
- Availability differs because the MES counts the whole shift (08:00–12:00, 13:00–17:00) and the sim only the
  session: the time outside the session shows as "No job card running". The progress log (Phase 11) explains each
  difference.
- On the downstream machines (test, packing) ERPNext counts the Work Order qty as the units, including units already
  scrapped upstream, so the MES shows P over 100 % in amber and Q = good / WO qty. That is an open question for the
  owner, not a fault of the page.
- A machine that is stopped right now shows **stopped**, with the reason (Phase 12): the sim opens the Downtime
  Entry when the stop starts and completes it when the stop ends. In the sim ERPNext the open entry has an empty
  To Time until then.

## 4. See the same run in the sim ERPNext

In the ERPNext tab (port 8010, never 8000):

| Open | What you should see (from the 2026-12-03 run) |
|---|---|
| Work Order `MFG-WO-2026-00205` | Status Completed, produced qty 3 of 5 |
| Job Card list, filtered on that Work Order | PO-JOB00369 Final Assembly @ P1-FAL-01: completed 4, process loss 1; PO-JOB00370 Hi-Pot & Function Test @ P1-TST-01: completed 4; PO-JOB00371 Packing @ P1-PCK-01: completed 3. Each has its time logs in simulated time |
| Stock Entry list, filtered on that Work Order | one Material Transfer for Manufacture, one Manufacture, both submitted |
| Downtime Entry list | DT-00009, P1-FAL-01, "Unplanned machine maintenance", 15 min (the breakdown) |

Since Phase 10 the sim also writes a Downtime Entry for every other stop of a running job when it ends: setup
("Excessive machine set up time"), quality hold ("On-machine press checks"), operator delay ("Machine operator
errors"), starved and blocked ("Other", with the cause in the remarks). A run of `oee-scenario` today therefore
shows more entries than the table above: the 40 min setup and the 15 min starvation have their own. This is what the
MES's own OEE (Phase 11) reads.

The console's Work Orders card shows "matches ERPNext" when its own count of good and rejected units agrees with
these Job Cards. The OEE card shows "units match ERPNext Job Cards" when the engine's units agree with them too.

## 5. Check the OEE numbers by hand

The definitions are those of the live mes_oee engine:
- **Availability (A)** = operating (RUNNING) time / planned production time. Planned production time is the window
  minus planned stops: OFFLINE, IDLE with no work or before the first job, and setup up to the 30 min allowance.
- **Performance (P)** = ideal cycle time × units made / operating time. The ideal cycle time is the routing's time
  per unit on the Job Card.
- **Quality (Q)** = good units / all units.
- **OEE** = A × P × Q.

P1-FAL-01, from the table above:
- A = 5251 / 7051 = 74.5 %
- P = 5 units × 840 s / 5251 s = 4200 / 5251 = 80.0 %
- Q = 4 / 5 = 80.0 %
- OEE = 0.745 × 0.800 × 0.800 = 47.7 %

Plant (all machines together, the way the live mes_oee adds up a plant):
- A = 7037 / 10637 = 66.2 %
- P = (5 × 840 + 4 × 240 + 4 × 180) / 7037 = 5880 / 7037 = 83.6 %
- Q = 11 / 13 = 84.6 %
- OEE = 46.8 %

`python sim/simsession.py oee-test` automates exactly this. It runs the same scenario, compares the engine with its own
hand calculation on every machine and the plant (to 1e-6), checks that the loss buckets add up to 100 %, then resets.
It passed 32/32 on 2026-12-03.

The loss Pareto turns every lost second into OEE points: loss seconds / planned production time × 100. The OEE plus all the
losses' points equals 100. The suggestions are ranked by plant points: the biggest gain for the plant comes first.

## 6. Drive a run yourself, by hand (optional)

In the console:
1. **New session:** tick one Work Order (for example MFG-WO-2026-00205), choose a speed (60× means one real second is one
   simulated minute), then **Create**, then **Start**.
2. **Next step**: press it once per step (load, check materials, transfer materials, start operation 1). Machine
   P1-FAL-01 turns RUNNING.
3. **Let the clock run before you produce.** At 60×, one FG-RH-800 unit on Final Assembly takes 840 s of simulated time,
   which is 14 s of real time. For 5 units, wait at least 70 s before you press **Next step** (produce). That button
   makes the operation's whole remaining quantity at once; type a number in "rejects" first if you want rejects.
   **Since Phase 10, pressing it too early is refused.** The message says how many units the running time allows and
   when the next one fits (owner decision 2026-12-03).
4. While it runs, use a machine tile's **Change state…** to cause a breakdown, a setup, a material shortage, and so on. The OEE
   card refreshes itself.
5. Carry on with Next step through operations 2 and 3, waiting each time: 240 s per unit on Hi-Pot & Function Test and
   180 s on Packing, which is 4 s and 3 s per unit at 60×.

**Why Performance can show more than 100 %.** If you press produce straight away, for example 5 units after 4
minutes of running against 14 min per unit, the engine computes 70 min of ideal work done in 4 min. That is
Performance 1800 %. It is not a calculation bug, and it does not come from having several workstations; it is one
machine reporting physically impossible production. The engine never caps on purpose
(docs/OEE-ARCHITECTURE-ASSESSMENT.md): capping would hide wrong data behind a believable 100 %. Instead the card
colours the value amber, shows the `PERFORMANCE_ABOVE_100` issue and adds a suggestion to check the ideal cycle time.
On such data the loss points stop meaning anything.

**Since Phase 10 the sim refuses it.** A produce that asks for more units than the operation's running time allows at
the ideal cycle time (with 2 % + 2 s tolerance) is refused with a clear message. Tests and "Run to end" pass the
explicit override `allow_over_speed=1`. The generator never needs it: it makes units from running time, so it cannot
produce this.

"Run to end" does every remaining step immediately with that override, so it gives Performance over 100 %. Use it
only to finish a Work Order quickly, not for OEE figures.

## 7. Clean up

```powershell
python sim/simsession.py reset --stop-active
```

This stops the session and restores the sim baseline in about 40 s. The console's **Reset sim** button does the same.
It only runs while the host reset runner (`python sim/simsession.py reset-watch`) is running; never run that alongside
a live test.
