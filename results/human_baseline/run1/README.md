# Human baseline · run 1 (29 Nov 2026)

Exploratory comparison required by competition rule 04. Small sample; indicative only.

- **Participants:** 2 team members. P1 = Eyaas Ajmal (background not stated on the sheet); P2 = Kiruthika Vijayakumar (no telecom experience, self-reported).
- **Protocol:** [docs/human_baseline/README.md](../../../docs/human_baseline/README.md): Auditor view (Incident and Map chapter 1 only), 8 minutes per case, self-timed, opposite case orders.
- **Completed:** 4 of the 6 planned case attempts. P1 did not complete DEV-004 and P2 did not complete DEMO-005.
- **Inputs:** [P1.json](../../../docs/human_baseline/submissions/P1.json), [P2.json](../../../docs/human_baseline/submissions/P2.json), copied from the answer sheets.
- **Scoring:** `project.evaluation.human_trial`, the same validator and independent simulator as the AI runs. Outputs: [human_rows.json](human_rows.json), [summary.json](summary.json).

## Results (weighted downtime, lower is better)

| Case | Human | Human time | Multi-agent | Single agent | CP-SAT, no AI |
|---|---:|---:|---:|---:|---:|
| DEMO-005 | P1: 6,390 | 4 min 20 s | 5,760 (14 s) | 5,760 (10 s) | 6,480 |
| DEV-001 | P1: 760 | 4 min 40 s | 760 (19 s) | 760 (8 s) | 5,760 |
| DEV-001 | P2: 760 | 6 min 10 s | 760 | 760 | 5,760 |
| DEV-004 | P2: 16,560 | 8 min (ran out) | 13,440 (15 s) | 13,440 (11 s) | 16,560 |

AI results are from the development tuning run on the same cases ([v14-dev-tuning run2](../../development/v14-dev-tuning-20261125/README.md), one repetition each, 25 Nov 2026).

## What this shows

- **Quality:** over the 4 human attempts, total weighted downtime was 24,470 for the humans versus 20,720 for the multi-agent workflow on the same cases (humans **18 % higher**) and 34,560 for CP-SAT without AI (humans 29 % lower).
  - Humans matched the agents on DEV-001 (both participants).
  - Humans were behind on DEMO-005 (+630) and DEV-004 (+3,120).
- **Time:** humans took 4–8 minutes per case (mean 5.8 min); the multi-agent workflow took 14–19 s, about **20× faster**.
- **Validity:** all 4 human plans were valid. 5 of the 10 jobs the humans submitted were dropped by the scorer as not needed, or as faults the reports did not establish.
- **Critical services:** human plans left critical services down for 720 minutes on DEMO-005 and DEV-004 and 0 on DEV-001.

## Limits

- 2 participants and 4 case attempts; no statistical claim is made.
- Participants are team members who built parts of the system.
- Both participants wrote the same C2 job list for DEV-001, and P1 wrote the same list for DEMO-005 and DEV-001.
- P2 finished DEV-004 about 40 s after the 8-minute limit; the job was written before the limit and is recorded as 8 minutes, ran out of time.
- The AI comparison uses one development run per case, not the held-out set.
