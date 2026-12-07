# Gap 1 and Gap 2: slide 4 and live demo script

**Speaker:** Ihthisham. **Time:** 5:00–8:30 (3 min 30 s).
**Before this, at 1:10–5:00:** the DEMO-005 live demo on slide 3, exactly as in the presentation script.
**After this, at 8:30:** Eyaas, slide 5 (multi-agent design).
Every number below comes from the app or from `project/evaluation/gap2_compare.py` on synthetic data.

## Set up before the talk (about 5 minutes)

Use a second browser tab, **Tab B**, so the DEMO-005 tab stays untouched.

1. In Tab B, sign in as **coordinator**, choose **DEMO-006**, and generate the plan (offline template, CP-SAT).
2. Sign out, then sign in as **manager**. Approve and simulate. It pauses at **minute 60** (the battery telemetry event).
3. Still as manager, click **Accept event update and replan**.
4. Sign out, then sign in as **coordinator**. Generate the new plan and **stay signed in**.
5. Clear the old care records:

   ```bash
   rm results/local_runs/community_care.sqlite
   ```

6. **Do not reload Tab B.** A reload signs you out and loses the plan. To change role, use Sign out.

## Script

| Time | On screen | Say |
|---|---|---|
| **5:00** | Slide 4 | "The judges gave us two gaps. **Gap 2:** an area that is waiting for repair can get worse, for example when a tower's battery runs down. **Gap 1:** the people in those waiting areas need help too, and today nobody records or coordinates them. We built both today." |
| **5:20** | Tab B → Planning → ② Inspect plan → **Watch list** | "This is DEMO-006 at minute 60. The operator's network monitoring has just reported that site S03's battery has about 30 minutes left. The **Live Priority Monitor** re-checked every waiting area. S03 moved from **2nd to 1st** and is now *Escalated*, citing report NMS-002." |
| **5:45** | Point at the *Why* and *Evidence* columns | "Only authoritative telemetry can escalate an area. A WhatsApp rumour or an 'URGENT' complaint never moves the queue. The weights come from the approved policy, never from a model, and the solver replans." |
| **6:00** | Stay on the Watch list | "We measured it on the same incident. Without the monitor, area C was dark for **180 minutes** after its battery ran out. With it, **30 minutes**. Weighted downtime fell from **860 to 745**. The honest trade-off: area B waits longer, so the longest single outage grew from 230 to 265 minutes." |
| **6:20** | Sidebar → **Community care** → Waiting communities | "Now Gap 1. Repairs still go to the most critical towers first. **RE:L!NK CARE** is a second queue, for people. Here the waiting community is S02, 2nd in the network queue, with repair planned at minute 265, and nobody has recorded its needs yet." |
| **6:40** | **Register needs:** S02, landmark *school*, 25 people, 4 vulnerable, medicine and water, **Urgent**, check-in in 1 minute → **Record needs** | "A community representative calls in: 25 people at the school, 4 of them vulnerable, they need medicine and water. Group level only: no names, no phone numbers." |
| **7:00** | **Response monitor** turns red: **LIFE-SAFETY** | "This is the problem we had to solve. S02 is low in the network queue, but this is a life-safety need. The rule is fixed and needs no AI: urgent, medicine or evacuation, and repair is an hour or more away." |
| **7:15** | Click **Escalate now** | "The coordinator escalates to the Restoration Manager in one click. The manager decides whether to raise the area's network priority and replan, or to keep the plan and send humanitarian help. Either way, a person decides." |
| **7:30** | **Community updates** tab | "And the people get information even with no network. **Community Relay** tells them the **nearest working signal**, S03, which is on battery until minute 90, the same battery Gap 2 just escalated. It also names the crew planned to reach them, which can carry a printed needs list." |
| **7:50** | **Share with agencies** tab | "Everything can go to the disaster management and relief agencies as JSON or CSV, group-level only." |
| **8:05** | Point at the dark **Coming soon** button | "Next release: a live link to the national disaster system, and cell broadcast to every phone in a waiting area." |
| **8:15** | Back to the slides | "We restore the network without leaving anyone behind. That is RE:L!NK running. Eyaas will now explain what happens under the hood." |

## If something goes wrong

- **The Watch list is empty, or S03 isn't escalated:** the minute-60 replan was not generated in Tab B. Stay on slide 4 and give the numbers from it (180 → 30 min dark, 860 → 745).
- **Registering is refused:** the group was already registered. Change the group reference to `G2`.
- **Out of time at 7:30:** skip Community updates and Share. Say the closing line from 8:15.

## Likely questions

- **How do you decide high and low priority?** The approved policy gives critical services weight 5 and others weight 1. CP-SAT minimises weighted downtime, so critical sites come first. Only verified telemetry can raise a site to weight 4 (escalated), and it can never overtake a critical one.
- **Does raising priority change the plan?** The manager's decision is recorded and signed. Applying it to the schedule needs a replan and a fresh approval; today that step is manual.
- **Is the data real?** No. The data is synthetic, and the authority actions are simulated: nothing is dispatched or sent.
