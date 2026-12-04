# Phase 7 Appsmith "Simulation Centre" (superseded, kept for reference)

On 2026-12-03 (Phase 8) the owner decided the simulator must not be part of the deployable MES application: it is a
test tool for the OEE work. The Simulation Centre page, its `ErpSim` datasource and query were therefore taken out of
`appsmith/app/MES_TEST.json` (restored to the committed version) and the Appsmith README section was removed.
The simulator's UI is now the sim console served by the sim site itself (`sim/README.md`, "Sim console").

Nothing here is used. Kept so no Phase 7 work is lost:
- `MES_TEST.with-simulation-centre.json`: the export as it was at the end of Phase 7 (the committed export plus the
  page, datasource and query).
- `simulation_centre.js` / `.css`, `add_simulation_centre.py`, `sim_page_check.js`: the widget and its tooling.
- `README-section.diff`: the removed Appsmith README section.
The real Appsmith on :8081 was never changed.
