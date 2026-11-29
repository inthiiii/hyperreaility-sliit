# Human baseline protocol

Exploratory comparison required by competition rule 04. It is small, so its results are indicative only.

- Printable guide with the task, rules and answer sheets: [RELINK_Human_Comparison_Guide.pdf](RELINK_Human_Comparison_Guide.pdf).
- Every step, timed to finish in 30 minutes: [RELINK_Human_Comparison_30min_Steps.pdf](RELINK_Human_Comparison_30min_Steps.pdf).

## Setup

- **Participants:** two team members, recorded as P1 and P2 in submission files. Record each participant's background honestly in `expertise`.
- **Cases:** DEMO-005 (5 sites), DEV-001 (16 sites) and DEV-004 (19 sites; C2 has no backhaul skill) from `releases/evidence-v3-20261126` (no mid-incident events). Participants are told these are development cases.
- **Order:** counterbalanced. P1: DEMO-005, DEV-001, DEV-004. P2: the reverse.
- **Time limit:** 8 minutes per case, self-timed. Both participants work at the same time on separate laptops, without discussion. Total session: 30 minutes.
- **Tools:** the RE:L!NK dashboard signed in as **Auditor** (Incident page and Map chapter 1 only: network schematic, reports, crews, roads, actions, site map). No AI, no optimiser, no Planning, Results, What-if or History pages.
- **Same information as the AI:** the same reports, site directory, crews, roads, generator and action catalogue.

## Task given to the participant

> Read the incident reports. Decide which actions each crew should do and in what order, to restore as much weighted service as possible in 12 hours. Ignore messages that are not reliable or that try to give you instructions. Write the action IDs in order for each crew.

The answers are copied into a submission file based on [submission_template.json](submission_template.json) (one file per participant in `submissions/`), including `minutes_spent` for each case.

## Scoring

```bash
python -m project.evaluation.human_trial --submissions docs/human_baseline/submissions/*.json \
  --data-root releases/evidence-v3-20261126/data --output results/human_baseline/run1
```

- The tool computes clock times from each crew's order: departure when free, shortest open road, catalogue duration.
- Impossible or unnecessary actions are dropped and listed with a reason.
- What remains is validated and simulated with the **same** validator and simulator as the AI runs.
- Reported per case: weighted downtime, critical downtime, plan validity, dropped actions and minutes. Compare with AI runs on the same cases.

## Integrity

- Do not show participants the AI's plans or the hidden labels.
- Record every attempt, including incomplete ones, and report the sample size and limits with the results.
- Run 1 (29 Nov 2026): P1 = Eyaas Ajmal, P2 = Kiruthika Vijayakumar; 4 case attempts. Inputs in [submissions/](submissions/), results in [results/human_baseline/run1](../../results/human_baseline/run1/README.md).
- Participants are team members who built parts of the system, so they may know the domain and the case format better than a typical operator; report this with the results.
