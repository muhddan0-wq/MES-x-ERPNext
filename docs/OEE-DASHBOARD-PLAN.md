# Plan: the MES dashboard on simulated data, plus the overview → detail OEE dashboard (Phase 11)

## Owner request and decisions, 2026-12-03

The point of the simulator is to see OEE in the **MES dashboard**. The owner wants a plant overview with one tile per
workstation showing A / P / Q; clicking a tile opens that workstation's detail. Reference pictures are kept outside
git: `F:\ERPsessions\erpsim\reference\dashboard-overview.webp` and `dashboard-detail.webp`. They are layout references
only: build our own design in the MES style, and do not copy any vendor's look, names or logo.

The owner chose:
1. **A second MES instance on the simulator.** The unchanged MES app is installed by the existing box installer
   (`box/setup/mesbox.py`) against the simulator's ERPNext (http://localhost:8010), in its own AppSmith on port 8082.
   The MES on 8081 stays on live ERPNext (8000) and is not touched.
2. **mes_oee installed on the sim site.** This reverses the Phase 9 "import-only" decision. The MES Plant Dashboard's
   OEE card then computes OEE from the simulator's ERPNext documents (Job Card time logs, Downtime Entries, working
   hours, OEE Cycle Standards and Downtime Rules), exactly as it would in the plant. It needs a sim migration and a new
   sim baseline.
3. **The overview → detail dashboard is built in the MES Plant Dashboard** (`appsmith/app/MES_TEST.json`). It reads
   mes_oee, so it works on live data for the plant and on simulated data in the sim copy. This is MES product work.
4. **Timing: Phase 11, after the Phase 10 generator.** This avoids clashing with Phase 10's resets, and gives the
   dashboard realistic data spread over time.

## What stays true
- No simulator UI or SIMULATION banner inside the MES app. The MES app is the same for live and sim; only its connection
  (ERPNext URL and API key) differs. Simulator controls stay in the sim console (http://localhost:8010/sim-console).
- Live ERPNext (8000) is never written to by simulation work. The sim copy of the MES writes only to the sim ERPNext.
- `repos/mes_oee` definitions do not change without the owner.

## How the data flows after Phase 11

```
 sim console / generator ──► erpsim_session on the SIM ERPNext (8010)
                                 writes Job Cards + time logs, Stock Entries, Downtime Entries
                                        │
             MES (sim copy, AppSmith 8082) ──► mes_oee.api.get_oee / get_workstation_oee on the SIM site
                                        │
                     Plant Dashboard: overview tiles ──click──► workstation detail
```

**Known difference to check.** The sim console's OEE (Phase 9) is built from the simulator's machine states. The MES's
OEE is built only from what ERPNext records. A stop the simulator does not write as a Downtime Entry shows up in the
MES as unexplained idle. Phase 10 is asked to record every non-running state as an ERPNext Downtime Entry with a stop
reason, which is what an operator would do through the MES. Phase 11's acceptance then compares the two OEE figures
and explains any difference.

## What to build in Phase 11

### A. Connect the MES to the simulator
- Install mes_oee on `sim.localhost`: put it in the sim image's `apps.txt`, run `install --migrate`, and take a new
  baseline (see the Phase 5 entry). Remove or keep the import-only path; it must not be loaded twice.
- Run the box installer against the sim with a sim-only API user and a separate `.env`, kept outside git under
  `F:\ERPsessions\erpsim\`. It needs its own AppSmith container and volume on port 8082 and its own Compose project
  name, so `docker compose` on the live MES box never touches it. Check `mesbox.py check` first (read-only), and check
  that nothing points at port 8000.
- Make the sim reset keep the MES working: a reset restores the baseline, so the baseline must already contain the MES
  install (custom fields, DocTypes, Server Scripts, API user), or the reset must re-run the installer.
- Add a short section to `docs/SIMULATOR-WALKTHROUGH.md`: open http://localhost:8082, run a scenario, and watch the
  MES Plant Dashboard.

### B. The overview → detail dashboard in the MES Plant Dashboard

**Overview: one tile per workstation of the plant floor.**
- **Header:** the workstation name, and under it "time in state · state". The header colour is the current state as
  the MES knows it (from Job Cards and Downtime Entries): running green, idle blue, down red, setup / other stops
  orange, no data grey.
- **Ring:** the chosen metric, OEE by default, with a selector for A, P or Q. The big number is the parts made today.
  A small A · P · Q line sits under the ring.
- **Colours:** the body colour compares the metric with its target. A value over 100 % shows amber "check data", never
  green.
- **Footer:** the current job (Work Order · operation), and parts per hour as bars across the shift.
- **Top bar:** a machine filter, the metric selector and full screen. Clicking a tile opens the detail.

**Detail: one workstation.**
- An OEE ring with A / P / Q rings around it, and the target.
- Charts per hour (or per day for longer ranges): scrap, good quantity, and A / P / OEE, each with its target line.
- Downtime by reason, as horizontal bars.
- Suggestions and issues from mes_oee, and a back button.

**Data.** Use `mes_oee.api.get_oee` and `get_workstation_oee`; the latter returns each day's full engine result with
timeline segments. If per-hour series are needed, add a read-only mes_oee endpoint that runs the unchanged engine per
window. That is a code change to `repos/mes_oee`, so check with the owner; it adds no new formula. The live MES gets the
same dashboard, because it is the same app.

### Tests
- The sim copy's dashboard figures equal `mes_oee.api.get_oee` on the sim for the same day.
- The MES OEE and the sim console OEE agree, or every difference is explained (see "Known difference").
- The live MES on 8081 still loads and still points at 8000. The repo's AppSmith page smoke test passes.
- A sim reset leaves the sim copy of the MES working.
- The mes_oee engine tests, and all sim unit and live tests, still pass.

### Questions to ask the owner before building
- Which metric should the ring show by default, how should the colours compare with targets, and should the charts be
  per hour or per shift?
- If per-hour series are needed, may a read-only endpoint be added to mes_oee?
- Should the new dashboard replace the current Plant Dashboard page, or be added next to it?
