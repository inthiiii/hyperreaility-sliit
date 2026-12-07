# Gap 1: people in waiting areas. Build plan for finals day (RE:L!NK CARE)

Builders: **Ihthisham** and **Eyaas**, each using Claude Code, working at the same time.
Base: `main` after Gap 2 (PR #33 and #34 merged). Source idea: Kiruthika's *RE:L!NK CARE Gap 1 Implementation Guide*.
Target: **60 minutes** for the must-haves, plus 20 minutes of stretch work if time allows.

## 1. The gap and what the judges asked for

RE:L!NK sends crews to higher-priority areas first. People in the areas that are still waiting get nothing until help reaches them. Today nothing records:

- what they need,
- where they are,
- how many people need help.

Nobody coordinates them in the meantime either.

The requirement says the system must:

1. **Collect** the needs, whereabouts and number of people in lower-priority areas.
2. **Coordinate and support** them with the information they need until the relevant authorities arrive.
3. Do this **in a creative way**.

## 2. Our answer: RE:L!NK CARE, a second queue for people

> **A community can be last in the network queue and first in the humanitarian queue.**

| | Network restoration queue (exists) | Humanitarian care queue (new) |
|---|---|---|
| Orders by | approved policy weights, CP-SAT | reported urgency, then overdue check-ins, then time waiting |
| Decides | which site a crew repairs next | which community the coordinator handles next |
| Changes the plan? | yes | **never**: no new plan, approval or weight |

A new **Community Care** page with four tabs:

1. **Waiting communities.** Built automatically from the Gap 2 watch list of the current plan. The page shows:
   - every queued, non-critical area, including unscheduled ones;
   - the area's network rank and when help is planned;
   - "Needs not collected" until someone registers a group there.
2. **Register needs.** A group-level report:
   - where: the site and a landmark (for example "community hall");
   - how many people, and optionally how many are vulnerable;
   - what they need: food, water, medicine, shelter, evacuation, power or charging, communication;
   - an urgent flag, the source and the relay channel;
   - when to check in next.
3. **Coordinate support.** The care queue, with urgent items first. It also shows:
   - needs grouped by area;
   - a suggested authority category for each need;
   - a copyable referral for each request;
   - a status trail: Reported → Referral prepared → Referral sent → Authority acknowledged → Handed over.
4. **Community updates.** A plain-language message for a community representative to pass on, built only from recorded facts. It contains:
   - the area's status and when network help is *planned*;
   - the recorded needs and safe general guidance;
   - the next check-in time;
   - the *Community Relay* options in §3.

**Never Forget monitor:**
- A missed check-in turns the request red and adds a sidebar badge.
- A request stays open after the network is restored or the area's priority changes, until a handover is confirmed.

### Changes from Kiruthika's guide (and why)

| Her guide | This plan | Why |
|---|---|---|
| All logic in `project/ui/community_care_service.py` | A small package `project/care/` (pure logic and storage) plus `project/ui/community_care.py` (screen) | Two builders work in different files with no conflicts, and the logic is testable without Streamlit |
| Anyone authorised confirms handover | The **Restoration Manager** confirms handover; the coordinator prepares | Matches our rule that no role both prepares and approves |
| Clock left open | **UTC wall clock** throughout, with check-in times in minutes from now | Overdue check-ins work live in the demo; we never mix in the incident clock |
| Relay through representatives only | Plus **crew courier** and **nearest working signal** (§3) | The "creative way" the requirement asks for, built from data we already verify |

## 3. The creative part: Community Relay

Communities that wait have **no network**, so the system has to use what is still working. All three channels come from data RE:L!NK already has and has checked. None of them changes the schedule.

| Channel | Where it comes from | What the community update says |
|---|---|---|
| **Nearest working signal** | Sites that are up right now (the watch list's local check, plus sites not on it) and the sites' map positions | "The nearest working signal is at *Fictional site 03* (distance on the synthetic map grid). It runs on battery until minute 600." If the area's own site is on battery, the update says so: "Your local site works on battery until minute 600: charge phones and make calls now." When Gap 2 telemetry shortens a battery, the next update warns that this point is going dark. |
| **Crew courier** | The approved plan's crew routes (`travel_route`, `departure_min`, `work_start_min`) | "Crew C1 is planned at *site 02* from minute 215. A printed copy of the needs list and this update can travel with the crew." It shows only planned times and is never sold as dispatch. |
| **Representative relay** | Kiruthika's original idea | A copyable or downloadable message for a representative to share by phone, SMS, notice board or in person. Prepared, sent and received are recorded separately. |

One sentence for the judges: *"When an area has no network, RE:L!NK still finds a way to reach it: the nearest tower that still works, the crew that is already driving past, or a person who can carry the message."*

## 4. Rules this keeps (from CLAUDE.md)

- **The network plan is untouched.** Care records live outside the incident input, so the state hash, plan ID and approval never change. A test checks this.
- **No model calls.** Everything is a deterministic template, and no model sets urgency.
- **Agents never see truth.** `project/care` reads only the visible incident, the current plan and the watch list, never `project.data.evaluator`.
- **Frozen data stays frozen.** Nothing in `releases/*` or `results/final/*` changes.
- **No personal data.** Records are group-level only, with no names or phone numbers. Notes that contain a phone-like number are rejected. All data is synthetic.
- **Honesty.**
  - Authority actions are labelled *simulated*.
  - "Planned help at minute X" is a plan, not a promise or proof of restoration.
  - Group counts can overlap, so we never add them up as "unique victims".
  - The watch list checks each site's own equipment, link and power. A site behind a broken parent link can be missed. Say so on the page.
- **Storage.** SQLite in `results/local_runs/community_care.sqlite`, which is already git-ignored. It uses parameterised SQL, one transaction per write and records scoped to the incident.

## 5. Shared contract (agree on this first; do not change it without telling the other person)

### Permissions, `project/auth/roles.py` (owner: Ihthisham)

| Permission | Roles |
|---|---|
| `register_need` (record or update a community needs report or check-in) | NOC Coordinator, Field Supervisor |
| `coordinate_care` (prepare a referral or update; mark it sent or acknowledged) | NOC Coordinator |
| `confirm_handover` (confirm an authority has taken over) | Restoration Manager |
| Read the Care page | everyone with `view_incident`; the Auditor is read-only |

### Records, `project/care/schemas.py` (owner: Ihthisham, **first commit**)

```python
NEEDS = ('food', 'water', 'medicine', 'shelter', 'evacuation', 'power_charging', 'communication')
STATUSES = ('reported', 'referral_prepared', 'referral_sent', 'authority_acknowledged', 'handed_over')
CHANNELS = ('representative', 'crew_courier', 'signal_point', 'notice_board', 'in_person')

class CareRequest(Contract):            # Contract = project.core.schemas.Contract (extra='forbid')
    request_id: str                     # uuid4
    scenario_id: str
    site_id: str                        # must be a site of the incident
    group_ref: str                      # e.g. "G1", unique per (scenario, site)
    landmark: str                       # 1-120 chars
    people_count: int                   # >= 1
    vulnerable_count: int | None = None # <= people_count
    needs: list[str]                    # non-empty subset of NEEDS, no duplicates
    urgent: bool
    source: str                         # e.g. "community representative by phone"
    relay_channel: str                  # one of CHANNELS
    notes: str = ''                     # <= 500 chars, no phone-like numbers
    recorded_by: str                    # user.label
    created_at: datetime                # UTC
    next_checkin_at: datetime           # UTC, after created_at
    status: str = 'reported'

class CareUpdate(Contract):
    update_id: str
    request_id: str
    kind: str          # 'status' | 'message' | 'checkin' | 'interim_support'
    actor: str
    at: datetime       # UTC
    status_to: str | None = None
    recipient: str | None = None        # authority category or "community representative"
    channel: str | None = None
    message: str | None = None
    delivery: str | None = None         # 'prepared' | 'sent' | 'received' | 'undelivered'
    interim_support: str | None = None
    outstanding_needs: list[str] = []
    next_checkin_at: datetime | None = None
    note: str = ''
```

Status moves only one step forward. `handed_over` needs `confirm_handover` and a note. A check-in or interim support never changes the status.

### Logic and storage, `project/care/service.py` (owner: Ihthisham)

```python
# As built on finals/gap1-core. Every write takes an optional now= (UTC) for tests; times are UTC datetimes.
waiting_areas(choice, session, root) -> list[dict]  # rows: site_id, label, waiting (bool), network_rank, tier,
                                                    #       scheduled_at_min, severe_at_min, assessed, open_requests,
                                                    #       people_reported (None until assessed; groups may overlap)
                                                    # raises CareBlocked('Generate a plan ...') without a current plan
register_request(root, choice, session, user, *, site_id, group_ref, landmark, people_count, needs, urgent,
                 source, relay_channel, next_checkin_at, vulnerable_count=None, notes='') -> CareRequest
                                                    # require 'register_need'; same (incident, site, group_ref) updates
list_requests(root, scenario_id) -> list[CareRequest]
care_queue(root, scenario_id, now=None) -> list[dict]  # rows: request, open, overdue, outstanding_needs, waited_min,
                                                       # updates; urgent first, then overdue, then oldest; never network rank
overdue(root, scenario_id, now=None) -> list[CareRequest]
advance_status(root, request_id, user, to, note='') -> CareUpdate      # one step; note needed from referral_sent on
record_checkin(root, request_id, user, outstanding_needs, next_checkin_at=None, interim_support=None, note='')
record_message(root, request_id, user, recipient, channel, message, delivery, note='') -> CareUpdate
history(root, request_id) -> list[CareUpdate]
# Errors: CareBlocked (show the message), PermissionDenied (role), pydantic ValidationError (bad input).
```

### Relay and text, `project/care/relay.py` (owner: Eyaas)

```python
AUTHORITY = {'food': 'Relief distribution team', 'water': 'Water relief team', 'medicine': 'Medical response team',
             'shelter': 'Local disaster management team', 'evacuation': 'Emergency rescue authority',
             'power_charging': 'Local disaster management team', 'communication': 'Telecom support coordinator'}
recommend_authorities(needs) -> list[str]                 # generic categories, never contacts
signal_points(state, plan, site_id, minute) -> list[dict] # nearest working sites: site_id, label, distance, until_min
crew_contacts(plan, site_id) -> list[dict]                # crew_id, arrives_min (planned), action_id
referral_text(request, area_row) -> str
community_update_text(request, area_row, signal, crews, guidance='') -> str
```

The text contains only recorded facts. There is no invented arrival time and no promise of aid. When something is urgent, the text tells people to seek emergency help through any safe channel instead of waiting for restoration.

## 6. Who builds what

The two of you touch **different files**, so there are no merge conflicts.

### Ihthisham: records, rules and the waiting list

Branch: `finals/gap1-core`

1. **Minutes 0–8, do this first:**
   - `project/care/__init__.py` and `project/care/schemas.py` (§5);
   - the three permissions in `roles.py`;
   - one test.

   Commit and push so Eyaas can branch from it.
2. `project/care/store.py`: SQLite with two tables (`requests` and `updates`), plus `connect(root)` and a schema created on first use. It uses parameterised SQL and one transaction per write.
3. `project/care/service.py`: every function in §5. Each write calls `project.auth.require` first.
   - `waiting_areas` uses `rows_for(result, committed=committed_work(session))` read-only.
   - It filters to `rank is not None`, not `under_way`, and tier `standard` or `waiting`.
   - It keeps any site with an open request even when the site leaves the list.
4. Tests in `tests/care/test_service.py`:
   - waiting areas come from the real DEMO-006 plan (S04, S02 and S03; never S01, which is critical);
   - with no plan, or a stale plan, it is blocked;
   - the count, needs, vulnerable count, phone number and site validation;
   - the same group again updates the record instead of duplicating it;
   - incident isolation (DEMO-005 never sees DEMO-006 records);
   - Auditor and Field writes are blocked where they should be;
   - urgent sorts first whatever the network rank is;
   - status moves only forward, and only the manager can hand over;
   - overdue appears after the check-in time;
   - a request stays open after its site is restored;
   - **the plan ID, state hash and approval are unchanged after care writes.**

Claude Code prompt:

> Read docs/GAP1_BUILD_PLAN.md and CLAUDE.md. You own section 6 "Ihthisham": project/care/schemas.py, store.py, service.py, the three permissions in project/auth/roles.py, and tests/care/test_service.py. Start with schemas.py, the permissions and one test; run `python -m pytest -q tests/care tests/ui/test_auth_roles.py` and stop so I can commit and push. Then build store.py and service.py exactly to the contract in section 5. Reuse project.ui.watchlist.rows_for and committed_work read-only. Do not edit planner, schemas.py in project/core, priority_monitor, watchlist, forecast, simulation, releases/* or results/final/*, and do not touch Eyaas's files.

### Eyaas: relay, page and demo

Branch: `finals/gap1-care-ui`, created from `finals/gap1-core` after the first push.

1. `project/care/relay.py`: every function in §5.
   - **Nearest working signal:** a site is working if it is not in the watch-list rows, or if it is on battery and still powered. It ranks sites by straight-line distance on the sites' `x`/`y` grid and carries `until_min` for battery sites.
   - **Crew courier:** the first planned time any crew's route reaches the site (`travel_route` contains it; use `work_start_min` when it is the target).
2. `project/ui/community_care.py`: the four tabs in §2, using the existing styles and `theme.py` tokens only.
   - Copy and download buttons for referrals and updates.
   - Buttons hidden or disabled with the `needs_role` caption for roles without permission.
   - A "simulated authority" label on the acknowledgement and handover actions.
3. `project/ui/app.py`:
   - `'Community care'` in `PAGES`;
   - icon `'volunteer_activism'` in `ICONS`;
   - the route.
4. `project/ui/notifications.py`: badges such as `('Community care', 'N check-ins overdue')` for `register_need` or `coordinate_care` roles, and `('Community care', 'N handovers to confirm')` for the manager.
5. Tests:
   - `tests/care/test_relay.py`: the authority mapping; signal points on DEMO-006 (S03 is on battery, so it is a signal point at minute 0); crew contact times match the plan; the text has no ETA unless a plan time exists.
   - `tests/ui/test_community_care.py` (AppTest): the page renders with a plan, shows "Generate a plan first" without one, and the Auditor sees no write buttons.

Claude Code prompt:

> Read docs/GAP1_BUILD_PLAN.md and CLAUDE.md. You own section 6 "Eyaas": project/care/relay.py, project/ui/community_care.py, the Community care page entry in project/ui/app.py, the care badges in project/ui/notifications.py, and tests/care/test_relay.py plus tests/ui/test_community_care.py. project/care/schemas.py and the permissions already exist on finals/gap1-core; call the service functions in section 5 and do not change their signatures without telling Ihthisham. UI colours only from project/ui/theme.py. No model calls, no external services, no edits to planner, core schemas, priority_monitor, watchlist, releases/* or results/final/*. Run `python -m pytest -q` before each commit.

## 7. Timeline (T = start)

| Time | Ihthisham | Eyaas |
|---|---|---|
| T+0 – T+8 | Care schemas, permissions, one test → push `finals/gap1-core` | Read the plan; sketch the page layout |
| T+8 – T+35 | Store and service, then tests | `relay.py`, then the page with stubbed rows, then switch to the real service |
| **T+35** | **Merge both into `finals/gap1-live`**, run the demo flow below in the app | Same, together |
| T+35 – T+50 | Fix what the run shows; full test suite | Badges, copy/download, UI tests |
| **T+50 feature freeze** | Restart Streamlit, PR into `main`, merge with `--merge` | Rehearse the demo |
| T+50 – T+60 | Slide and script with the real counts from the run | `PROJECT_DETAILS.md §9` row for Gap 1 |

**If you're behind at T+35:**
- **Keep:** the waiting list from the real plan, registration, the care queue, referral text, check-in or overdue, and handover.
- **Drop first:** crew courier, then the badges, then downloads (keep copy).
- **Don't drop:** nearest signal. It is the creative part.

## 8. Demo of Gap 1 (about 75 s), on DEMO-006 at minute 0

Use the plan the coordinator just generated (the first part of the Gap 2 demo).

1. Open **Community care → Waiting communities**. S04, S02 and S03 are listed with their network rank, and S03 is last (help planned at minute 270). Each shows "Needs not collected".
2. **Register needs** at S03, community hall: 25 people, 4 vulnerable, medicine and water, urgent, reported by the community representative by phone, check-in in 2 minutes.
3. **Coordinate support:** S03's request is **1st in the care queue** while S03 is **4th in the network queue**. The suggested authorities are the medical response team and the water relief team. Prepare the referral and mark it *sent (simulated)*.
4. **Community updates:** S03 is itself on battery, so the message says *"your local site works until minute 600: charge phones and make calls now"*. It also names the crew planned to reach S03, and a check-in time. (For S02 it would name S03 as the nearest working signal.) Mark it prepared, then sent.
5. Two minutes later the check-in is **overdue** (red, with a badge). Record the check-in: water delivered by volunteers, medicine still outstanding.
6. Sign in as the manager and **confirm handover (simulated)**. Then show that the network plan ID and its approval are unchanged.

One sentence: *"The network queue decides which tower we fix; the care queue makes sure the people waiting behind the last tower are recorded, reached and handed over, not forgotten."*

### What we report (only from the run)

- Waiting areas listed;
- areas assessed;
- group counts recorded (not "unique victims");
- urgent requests open;
- check-ins completed;
- simulated handovers;
- test results.

These measure coordination, not aid delivered or lives saved. We give no improvement percentages.

### Limits to say plainly

- All data is synthetic.
- Authorities and SMS are simulated; nothing is dispatched.
- The watch list checks each site's own equipment, link and power.
- Planned times are plans, not promises.
- The human study is still pending.

## 9. Enhancement: when a low-priority area has a life-safety need

The care queue alone had a hole: crews and generators go to the high-priority towers, so an urgent need in a waiting area could still sit behind them. Now:

- **Life-safety rule (fixed, no model):** urgent, needs medicine or evacuation (or vulnerable people), and network help is 60+ minutes away or not scheduled.
- **Response monitor** at the top of Community care. It shows:
  - a response clock per request;
  - targets: an urgent referral sent within 15 min and acknowledged within 30 (others within 60 and 120);
  - a breach flag and one **quick action** per row.
- **Escalate now** (coordinator) → **manager decision** (Restoration Manager):
  - *raise network priority*: a signed request to replan with this area first; the approved plan stays bound until a new plan is approved;
  - or *keep*: the humanitarian response only.
  - The manager gets a sidebar badge.
- **Share with agencies:** a group-level situation report (JSON `relink-care-sitrep/1` and CSV) for disaster management, health and relief agencies. It has no names, phone numbers or reporter fields, and says that counts can overlap.
- **Coming soon (disabled button):** a live agency link plus cell broadcast to every phone in a waiting area.
