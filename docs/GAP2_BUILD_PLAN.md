# Gap 2: waiting areas that turn severe. Build plan for finals day

Build time: **1.5 hours**. Builders: **Ihthisham** and **Eyaas**, each using Claude Code, working at the same time.
The normal demo stays on **DEMO-005**. Gap 2 is shown only on a new incident, **DEMO-006**.

## 1. The problem

An area's priority is set once, at the start. A lower-priority area can get worse while it waits: for example, a site running on batteries goes dark when the batteries run out. Today it would still sit at the back of the queue.

## 2. Our answer: the Live Priority Monitor

A deterministic monitor that re-checks every waiting area whenever verified evidence changes, raises an area that is getting worse, explains why, and asks for a new plan. It needs no extra AI model, and no model sets a weight or a rank (rule 5).

It combines the three team ideas:

| Layer | Idea | What it does |
|---|---|---|
| 1. Waiting factor | Eyaas | Minutes waited are shown on the watch list (+1 after 120 min, +2 after 240 min) as a review factor. **Not a scheduling weight:** we tested a weight that rises with clock time on DEMO-005 and CP-SAT then *delayed* the fuel-limited generator from minute 115 to 240, because later minutes were worth more. So the scheduler uses constant weights, and only verified escalation changes them. |
| 2. Verified escalation | Eyaas + Ihthisham's live NMS data idea | Network telemetry (battery level, mains status) from the operator's NMS is an authoritative source. When it says a site's battery ends within 60 min, the site is raised to the **escalated** tier (`critical_weight − 1`). Free-text reports ("URGENT", complaints, social media) never escalate anything, because escalation only reads structured, authoritative telemetry. |
| 3. Predict before severe | Eyaas | A site on battery counts as **up until the battery runs out**. CP-SAT can then see that the site will go dark and schedule help before it does. |
| Watch list | Kiruthika | One row per waiting area: tier, reasons with evidence IDs, minutes waited, when it turns severe, when help is scheduled, at-risk flag, and its rank before and after the change. Kiruthika's four factors (severity, service importance, verified deterioration, waiting time) are the **reason columns**; the number that drives the schedule is the effective weight. |

The live feed: we have no real operator API, so DEMO-006 uses a **simulated NMS feed**. It arrives as a scheduled incident event at minute 60, through the existing pause → accept update → replan → re-approve flow. The connector point is real; say plainly that the feed is simulated.

### Rules this keeps

- **Frozen data unchanged.** Every new field is optional with `exclude_if`, so `releases/*` and `FREEZE.json` hashes do not change. With no `escalation` section in the policy, the planner behaves exactly as today. A test checks this.
- **Main metric unchanged.** Weighted downtime is still scored with the constant base weights. Two new metrics sit beside it.
- **Approval expires on change.** The new fields are part of the incident input, so any change alters the state hash and cancels the old approval.
- **Agents never see truth.** The battery truth and the new event live only in `data/evaluation/` and `project/data/evaluator.py`.

## 3. Shared contract (agree on this first; do not change it without telling the other person)

### Visible incident data, `project/core/schemas.py` (owner: Ihthisham)

```python
class Site(Contract):
    ...
    backup_until_min: int | None = Field(default=None, exclude_if=lambda v: v is None)   # battery keeps the site up until this minute
    backup_evidence_id: str | None = Field(default=None, exclude_if=lambda v: v is None)  # report_id of the authoritative NMS telemetry

class Escalation(Contract):
    wait_steps: list[tuple[int, int]]        # [(120, 1), (240, 2)]: minutes down -> extra weight
    escalate_within_min: int                 # 60: battery ends within this many minutes -> escalated tier
    evidence_id: str                         # the manager-approved policy record

class Policy(Contract):
    ...
    escalation: Escalation | None = Field(default=None, exclude_if=lambda v: v is None)
```

Power rule (planner, forecast **and** both simulators must use the same one):
`powered(site, t) = grid_power_ok or generator running at t or (backup_until_min is not None and t < backup_until_min)`

### Monitor, `project/core/priority_monitor.py` (owner: Ihthisham)

```python
def effective_weight(service, state, minute) -> int   # constant over time; critical_weight - 1 when escalated
def waiting_extra(service, state, minute) -> int      # watch-list factor only
def watch_list(state, plan, previous_plan=None) -> list[dict]
# each row: site_id, service_ids, base_weight, weight_now, tier ('standard'|'waiting'|'escalated'|'critical'),
#           reasons (list[str]), evidence_ids (list[str]), waited_min, severe_at_min, scheduled_at_min,
#           at_risk (bool), rank, previous_rank
```

### Evaluator truth and event, `project/data/evaluator.py` (owner: Eyaas)

```python
class TruthSite(_Truth):
    equipment_ok: StrictBool
    grid_power_ok: StrictBool
    backup_until_min: int | None = Field(default=None, exclude_if=lambda v: v is None)

class TruthPatch(_Truth):        # crew fields become optional; existing files keep their hashes
    crew_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    available_until_min: int | None = Field(default=None, exclude_if=lambda v: v is None)
    site_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    backup_until_min: int | None = Field(default=None, exclude_if=lambda v: v is None)
    # validator: exactly one of (crew_id + available_until_min) or (site_id + backup_until_min)
```

A battery event: at `at_min`, set the truth and the **visible** `backup_until_min` (and `backup_evidence_id` = the event's report_id) for that site, add the NMS report to observations, and require a replan, exactly like the crew-loss event. Started work continues; unstarted work is cancelled pending fresh approval.

## 4. DEMO-006, the Gap 2 incident (owner: Eyaas, starting draft to tune)

Files: `data/processed/agent_inputs/demo/DEMO-006.json` and `data/evaluation/ground_truth/demo/DEMO-006.json`. Copy DEMO-005 as the base so the map coordinates and the format are right.

| Area | Site | Service | Visible at minute 0 | Truth |
|---|---|---|---|---|
| A, severe | S01 | critical, weight 5 | equipment fault | same |
| B, partial | S02 | standard, weight 1 | equipment fault | same |
| C, minor | S03 | standard, weight 1 | grid down, **on battery until minute 600** (NMS report) | battery actually ends at **minute 120** |
| D | S04 | standard | link fault | same |

- Crew C1 does equipment work and generator deployment; crew C2 does link work only. Generator G1 is at the depot, with 720 min autonomy and 15 min deployment.
- **The plan at minute 0** should be: C1 repairs A, then B, then takes G1 to C (C looks safe until 600).
- **Event at minute 60** (`source_type: authoritative_snapshot`): "NMS telemetry: S03 battery degraded, about 30 minutes left." `backup_until_min = 90`.
- **Expected result:** without the monitor, C goes dark from minute 90–120 until G1 arrives after B (about minute 260). With the monitor, the replan at minute 60 raises C to the escalated tier, and C1 takes G1 to C straight after A, before B. C moves from 3rd to 1st on the watch list.
- **Tune the durations and travel times** with the offline template planner until this happens. The numbers in the slides must come from the runs, never be typed in.

### New metrics, `project/simulation/metrics.py` (owner: Eyaas)

- `longest_outage_min`: the longest continuous unavailable interval of any service.
- `dark_after_backup_min`: the minutes a service at a battery site was down after its battery ran out (severe while waiting).

Both are optional additions to the metrics dict; existing keys and values stay as they are.

## 5. Who builds what

The two people touch **different files**, so there are no merge conflicts.

### Ihthisham (with Claude Code): the engine and the screen

Branch: `finals/gap2-core`

1. **Minutes 0–10, do this first:** the schema fields in section 3 plus one test. Commit and push so Eyaas can branch from it.
2. `project/core/priority_monitor.py`: `effective_weight` and `watch_list`.
3. `project/core/planner.py`: the per-slot weight becomes `effective_weight(service, s, t*SLOT)`, and the power rule includes the battery. Do the same in `greedy_plan`.
4. `project/core/forecast.py`: the same power rule (the Reviewer and the validator compare against it).
5. `project/ui/watchlist.py` plus a hook in Planning **② Inspect plan** (a "Watch list" tab) and a sidebar badge "Area worsening: replan needed".
6. Tests in `tests/core/test_priority_monitor.py`:
   - no escalation section means plans are identical to today (run on DEMO-005 and two development cases);
   - the cap holds;
   - a non-authoritative report never escalates;
   - an escalation changes the state hash and cancels the approval;
   - an unchanged watch list does not reorder.

Claude Code prompt:

> Read docs/GAP2_BUILD_PLAN.md and CLAUDE.md. You own sections 3 (schemas and monitor) and 5 (Ihthisham). Start with the schema fields and one test, run `python -m pytest -q`, and stop so I can commit and push. Then build priority_monitor.py, the planner and forecast changes, and the watch list UI. Never edit releases/* or results/final/*, and do not touch the files Eyaas owns.

### Eyaas (with Claude Code): the simulator, the incident and the proof

Branch: `finals/gap2-sim`, created from `finals/gap2-core` once the schema commit is pushed.

1. `project/data/evaluator.py`: `TruthSite.backup_until_min` and the battery `TruthPatch` (section 3).
2. `project/simulation/episode.py` (the interactive simulator the app uses) and `project/simulation/engine.py` (the isolated run): the battery power rule and the battery event, including the visible checkpoint snapshot (`_snapshot`) carrying the new `backup_until_min`.
3. `project/simulation/metrics.py`: the two new metrics.
4. The DEMO-006 input and truth files (section 4), tuned.
5. `project/evaluation/gap2_compare.py`: runs DEMO-006 twice (escalation on, and escalation off with no replan) and writes `results/local_runs/gap2/DEMO-006.json` with both results' weighted downtime, `dark_after_backup_min` and `longest_outage_min`.
6. Tests in `tests/simulation/test_battery_event.py`:
   - existing truth files load with identical hashes;
   - the battery expires at the truth minute;
   - the event pauses for a replan;
   - the new metrics are correct on a tiny hand case.

Claude Code prompt:

> Read docs/GAP2_BUILD_PLAN.md and CLAUDE.md. You own the evaluator, simulator, metrics, DEMO-006 data and the compare script (section 5, Eyaas). The schema fields in section 3 already exist on the finals/gap2-core branch. Never edit releases/* or results/final/*, never let project/core, project/agents or project/llm import the evaluator, and do not touch the files Ihthisham owns. Run `python -m pytest -q` before each commit.

## 6. Timeline (T = start)

| Time | Ihthisham | Eyaas |
|---|---|---|
| T+0 – T+10 | Schema fields → push `finals/gap2-core` | Read the plan, sketch DEMO-006, wait for the push |
| T+10 – T+50 | Monitor, planner, forecast, tests | Evaluator, simulators, metrics, DEMO-006 |
| **T+50** | **Merge both into `finals/live-build`**, run DEMO-006 end to end in the app | Same, together |
| T+50 – T+70 | Watch list UI, badge | Tune DEMO-006, run the compare script, tests |
| **T+75 feature freeze** | Full test suite, restart Streamlit, open the PR, merge with `--merge` | Rehearse the Gap 2 demo |
| T+75 – T+90 | Update slide 4 and the script with the real numbers | Fill `PROJECT_DETAILS.md §9` (AI use today) |

**If you're behind at T+50:**
- **Keep:** layer 3 (battery power), the battery event, DEMO-006 and the watch list.
- **Drop first:** the compare script. Instead, show the before and after ranks on the watch list and say the comparison is not measured yet.

## 7. Demo of Gap 2 (about 75 s, inside the 7:00 "built today" step)

1. Switch the active scenario to **DEMO-006**. Generate a plan, approve it as manager, and simulate.
2. The simulation **pauses at minute 60**: "NMS telemetry: S03 battery degraded, about 30 minutes left."
3. Open the **Watch list**: C is red, severe at 90 and scheduled at about 260; the reason has the NMS report ID.
4. Click **Accept event update and replan**, generate and approve. C moves **3 → 1**, and the reason column shows why.
5. Simulate to the end. Show `dark_after_backup_min` with the monitor against without it, from the compare script.
6. Say it in one sentence: *"Waiting areas are re-checked every time verified telemetry changes; a site about to go dark jumps the queue, and a rumour can't do that."*

DEMO-005 stays the main demo and is untouched.
