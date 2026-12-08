# Edge devices and one OEE: plan (2026-12-07)

**Goal.** In a real plant, edge devices record what each machine actually does, and the MES computes OEE from that.
The simulator stays as a demo and test tool, but it feeds the MES through the **same path an edge device uses**, so
the MES and the sim console cannot disagree: they read the same records with the same function.

This plan needs changes to `repos/mes_oee` definitions, which need the owner's approval (START-PHASE-13 hard rule).

---

## 1. Why the two OEE figures can drift today

| | Sim console (8010) | MES (`mes_oee` on 8082 / live) |
|---|---|---|
| Machine running / stopped | the sim's own machine-state events | **inferred** from Job Card time logs |
| Planned idle | sim states (no work, OFFLINE) | Downtime Entries + OEE Downtime Rules |
| Units | sim produce events, per operation | Job Card `completed_qty` + `process_loss_qty` (carries upstream scrap) |
| Calculation | `mes_oee` engine, called from `erpsim_session.oee` | `mes_oee` engine, called from `mes_oee.plant` |

The engine is the same, but the two sides feed it different inputs. Today's fix (the sim writes planned-idle
Downtime Entries, commit `2f9d110`) translates sim facts into the documents the MES reads, so the figures match. A
translation can drift again whenever one side changes, though. In a real plant there is no sim to translate: the
machine's real state has to come from the machine.

**Fix in one line:** make machine events the input both sides read, and have one function produce OEE.

---

## 2. Target architecture

```
 PLC / sensors ──► Edge gateway ──(HTTPS, batched, idempotent)──►  mes_oee.api.record_events
 (run signal,      (state logic,                                          │
  part counter,     store-and-forward,                                    ▼
  fault bit)        NTP clock)                                  OEE Machine Event  (append-only)
                                                                          │
 Simulator ──────► "virtual edge" (same payload, source=SIMULATED) ───────┘
                                                                          │
 ERPNext: Workstation Working Hours (shift) · Job Card (work order, item, ideal time)
          Downtime Entry (operator's stop reason) · OEE Downtime Rule · OEE Cycle Standard
                                                                          │
                                                                          ▼
                                            mes_oee.api.get_oee  (THE one OEE function)
                                                │                         │
                                  AppSmith MES pages (8081 / 8082)   sim console (calls the same API)
```

### What each part owns

| Part | Owns | Does not do |
|---|---|---|
| **Edge gateway** | the machine's state (RUNNING / STOPPED / DOWN / OFFLINE), part counts, timestamps | reasons, planned vs unplanned, OEE maths |
| **Operator (AppSmith page)** | *why* a machine stopped (reason code on stops over a threshold) | timestamps (they come from the edge) |
| **ERPNext** | shifts, schedule (Job Cards), work order / item, ideal cycle time, Downtime Entry records | machine state |
| **mes_oee** | storing events, joining them with ERPNext context, the OEE calculation, reconciliation flags | — |
| **Simulator** | producing realistic events and ERPNext transactions for demos and tests | its own OEE maths (it calls `mes_oee`) |

---

## 3. The edge device in a real plant

**Hardware.** An industrial PC or gateway per line (e.g. Raspberry Pi CM4 industrial, Siemens IOT2050, Advantech),
or a software agent on an existing line PC.

**Signals, cheapest first:**
1. **Run signal** (machine cycling / spindle on), as a dry contact or PLC bit → RUNNING vs not running.
2. **Part counter** (good-part pulse, eject sensor) → units.
3. **Fault / alarm bit** → DOWN.
4. **Reject counter or reject bin sensor** → rejected units (else the operator books rejects).
5. With a PLC: read the tags over **OPC UA** or **Modbus TCP**; with newer kit, **MQTT** (Sparkplug B).

**State logic on the edge** (keep it simple and identical across machines):

| Condition | State |
|---|---|
| fault bit on | DOWN |
| run signal on | RUNNING |
| run signal off for longer than the micro-stop threshold (e.g. 120 s) | STOPPED |
| run signal off for less than the threshold | stays RUNNING; counted as a **minor stop** (a performance loss, as OEE defines it) |
| machine powered off / heartbeat lost | OFFLINE / UNKNOWN (decided server side from missing heartbeats) |

**Reliability rules (what makes it sync):**
- **Event ids:** each event carries `event_id = <device>-<boot>-<seq>`, and the server ignores a repeat. Retries never
  double count.
- **Store-and-forward:** events are written to a local queue (SQLite) first, then sent in batches. A network outage
  delays data but never loses it. A late event is placed by its own timestamp, not its arrival time.
- **Clock:** the device clock is NTP-synced. Each batch carries `sent_at`; the server flags drift over 5 s.
- **Heartbeat** every 60 s. No heartbeat for N minutes → that time is UNKNOWN (a loss under OEE Settings
  `unknown_time_is_loss`), shown as "no data", never silently counted as running.
- **Batching:** state changes are sent at once; unit counts are rolled up per minute (one event with `count`) so fast
  machines don't flood the API.
- **Auth:** one API key per gateway, on a dedicated ERPNext user that may only call `record_events`.

---

## 4. Changes in the MES (`mes_oee`)

### 4.1 New doctypes
- **OEE Machine** (1:1 Workstation): `data_source` (Edge / Manual / Simulated), `device_id`, `heartbeat_timeout_s`,
  `micro_stop_threshold_s`, `include_in_plant_oee`, `reason_prompt_after_s` (when to ask the operator for a reason).
- **OEE Machine Event** (append-only, insert-only): `event_id` (unique), `workstation`, `ts`, `event_type`
  (STATE / UNIT / HEARTBEAT), `state`, `count`, `good`, `item_code`, `job_card`, `source`
  (AUTOMATED / MANUAL / SIMULATED), `received_at`, `payload` (JSON). These rows are the raw record that history can
  be recalculated from.

### 4.2 New API
- `mes_oee.api.record_events(events: list)`: validates and inserts, skips duplicate ids, returns
  `{accepted, duplicates, rejected[]}`. Also a Server Script bridge `mes_oee_record_events`, so the AppSmith
  allowlist `^/api/method/mes_[a-z_]+$` stays unchanged.
- `mes_oee.api.machine_status()`: current state, since when, active Job Card, last heartbeat (for the live board).
- `mes_oee.api.uncoded_stops(workstation)` + `code_stop(...)`: the operator reason flow (4.4).

### 4.3 The calculation (`plant.py`)
For a workstation with `data_source = Edge` (or Simulated):
- **Running / stopped / down** come from OEE Machine Events, not from Job Card time logs.
- **Units** come from UNIT events (counted at that station, so no upstream-scrap problem). Rejects come from reject
  events, or from the operator's booking for *this* operation.
- **Work order and item** for each unit come from the Job Card active on the machine at that moment, which is used to
  look up the ideal cycle time.
- **Planned vs unplanned stops** come from the stop's reason (Downtime Entry + OEE Downtime Rule), plus one
  schedule rule computed by mes_oee itself instead of written by the sim:
  *a stopped machine with no Job Card scheduled or open for it is "No work scheduled" (planned).* The same rule works
  for real machines and the sim. The sim-written planned-idle entries (commit `2f9d110`) can then be retired.

For `data_source = Manual`, today's Job Card path stays as the fallback for machines without a device.

**Reconciliation flags** (shown amber, never hidden):
- machine RUNNING with no Job Card open → `RUNNING_WITHOUT_JOB`;
- Job Card time log open but machine stopped → `JOB_OPEN_MACHINE_STOPPED`;
- edge unit count ≠ Job Card `completed_qty` → `COUNT_MISMATCH`;
- no heartbeat → `NO_DATA`.

### 4.4 Reason coding (the operator's part)
The edge knows *that* a machine stopped, not *why*. When a stop lasts longer than `reason_prompt_after_s`, the MES
tablet page for that workstation shows it as **uncoded**. The operator picks a reason and the MES writes the
Downtime Entry with the edge's from/to times. Uncoded stops stay an unplanned loss labelled "Uncoded stop", so missing
reasons are visible rather than invented.

### 4.5 The other open issues
| Issue | Fix |
|---|---|
| Plant line averages all 13 shop-floor machines | Plant = machines with `include_in_plant_oee`; a machine with no work scheduled all shift has 0 planned time, so it drops out of availability on its own. |
| Downstream units (process loss carries upstream scrap) | Edge counts per station. Manual fallback: total = this operation's completed + its own rejects (owner approval: a mes_oee definition change). |
| Stopping a sim session reverts the rest of the shift to a loss | Goes away: the schedule rule decides "no work" from Job Cards, whatever the sim session is doing. |
| Pages read at different moments | Every OEE response carries `as_of`; pages show it. Closed shifts are frozen in an **OEE Summary** (per machine, shift), so past figures never move. |

---

## 5. The simulator after this

- It posts its machine states and unit counts to `record_events` with `source = SIMULATED`, exactly like a gateway.
  Its Job Card and Stock Entry transactions stay as they are (they are the ERPNext side).
- Its machines are OEE Machines with `data_source = Simulated`.
- The sim console's OEE card calls `mes_oee.api.get_oee`, so there is one number. The console keeps its own extra
  analytics (loss buckets, suggestions) on top of that number.
- A **virtual edge** mode: the reference gateway (6.E) can read simulated I/O from the sim instead of real pins, so a
  demo runs the real gateway code end to end.
- Tests: `mes-oee-test` becomes "MES figure == console figure, exactly", which holds by construction.

---

## 6. Build order (one phase per session, as before)

| Phase | Delivers | Done when |
|---|---|---|
| **A. Event store + API** | OEE Machine, OEE Machine Event, `record_events` (idempotent, batch), `mes_oee_record_events` bridge, unit tests | a batch posted twice is stored once; bad events rejected with reasons |
| **B. Event-based calculation** | `plant.py` uses events for Edge/Simulated machines; schedule rule for "no work"; reconciliation flags; Manual fallback unchanged | engine tests on event fixtures; existing Job Card tests still pass |
| **C. Sim as an edge** | sim posts events; console calls `get_oee`; sim planned-idle entries retired; `mes-oee-test` asserts equality | 8082 and 8010 show identical A/P/Q/OEE per machine, for running, paused and stopped sessions |
| **D. Operator reason coding** | AppSmith page: uncoded stops → Downtime Entry | a stop over the threshold appears, and coding it changes it from "Uncoded stop" to the chosen reason in OEE |
| **E. Reference edge gateway** | `edge/` folder: Python agent (OPC UA / Modbus / GPIO / MQTT inputs), state logic, SQLite store-and-forward, heartbeat, config per machine; virtual-I/O mode driven by the sim | a pulled network cable loses nothing; replay produces identical OEE |
| **F. Plant scope, units, summaries** | `include_in_plant_oee`; per-station units in the manual fallback; OEE Summary per shift; `as_of` on pages | plant line = in-scope machines only; past shifts stable |
| **G. Pilot on one real machine** | one gateway on one workstation, run in parallel with manual Job Card booking for a week | edge vs Job Card discrepancies explained, thresholds tuned |

Live (8000 / 8081) gets nothing until phase G, and then only with the owner's go-ahead.

## 7. Decisions needed from the owner
1. Approve the `mes_oee` definition changes (event-based running time for Edge machines; per-station units; the
   schedule-based "no work" rule).
2. The micro-stop threshold (default proposed: 120 s) and when to prompt for a reason (default proposed: 5 min).
3. The edge hardware / protocol to target first (proposed: OPC UA, with a GPIO/Modbus fallback for older machines).
4. Whether unknown time (no heartbeat) counts as a loss (proposed: yes, shown as "No data").
