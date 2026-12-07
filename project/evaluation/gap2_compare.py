"""Gap 2 comparison: the same incident with and without acting on battery telemetry.

Evaluator-side only (reads hidden truth). Both arms use the offline template
planner, so no paid API calls are made and the run is deterministic.

* ``without_monitor``: the minute-0 plan runs to the end. The NMS update at
  minute 60 is ignored, so the queue is never re-checked.
* ``with_monitor``: the incident pauses at the NMS update, the planner re-plans
  from the checkpoint with the new battery telemetry, and the fresh plan is
  approved and simulated to the end.

Both arms are scored against the same truth with the constant base weights.

    python -m project.evaluation.gap2_compare            # DEMO-006
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from project.core.coordinator import Coordinator
from project.core.integration import CoreSession
from project.core.state import digest
from project.data.evaluator import EvaluatorLoader
from project.data.loader import REPO_ROOT, CaseLoader, load_case
from project.simulation.engine import _simulate_static
from project.simulation.episode import IncidentEpisode

OPERATOR = 'gap2-compare'
METRICS = ('weighted_downtime_min', 'dark_after_backup_min', 'longest_outage_min',
           'critical_service_downtime_min', 'services_available_at_horizon_end')


def _order(plan):
    return [{'action_id': a.action_id, 'crew_id': a.crew_id, 'work_start_min': a.work_start_min,
             'work_end_min': a.work_end_min} for a in sorted(plan.actions, key=lambda a: (a.work_start_min, a.crew_id))]


def _prepare(core, scenario):
    run = core.prepare(Coordinator(), scenario, 'template')
    if run.status != 'awaiting_approval':
        raise RuntimeError(f'Planner did not offer a plan for approval: {run.status} {run.reasons}')
    return run, core.approve(OPERATOR)


def _arm(result, plans):
    return {'metrics': {k: result.metrics.get(k) for k in METRICS},
            'service_availability': {sid: v['intervals'] for sid, v in result.run_metadata['service_availability'].items()},
            'plans': plans}


def compare(case: str = 'DEMO-006') -> dict:
    scenario = load_case(CaseLoader().find(case))
    truth = EvaluatorLoader().load(case)
    battery_events = [e for e in truth.future_events if e.truth_patch.kind == 'battery']
    if not battery_events:
        raise ValueError(f'{case} has no battery event to compare')

    core = CoreSession()
    run0, approval0 = _prepare(core, scenario)
    without = _simulate_static(scenario, run0.plan, approval0, truth, state=run0.state)

    core = CoreSession()
    run0b, approval0b = _prepare(core, scenario)
    episode = IncidentEpisode(scenario, truth)
    episode.advance(scenario, run0b.plan, approval0b, state=run0b.state)
    if not episode.paused:
        raise RuntimeError('The incident did not pause at the battery event')
    checkpoint = episode.checkpoint()
    run1, approval1 = _prepare(core, checkpoint)
    with_ = episode.advance(checkpoint, run1.plan, approval1, state=run1.state)
    if not episode.complete:
        raise RuntimeError('The incident did not finish after the replan')

    try:
        commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=REPO_ROOT, capture_output=True,
                                text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    event = battery_events[0]
    return {
        'case': case,
        'scenario_hash': digest(scenario),
        'git_commit': commit,
        'planner': 'offline template baseline (no model calls)',
        'scoring': 'weighted downtime uses the constant base weights, as in the benchmark',
        'battery_event': {'at_min': event.at_min, 'site_id': event.truth_patch.site_id,
                          'backup_until_min': event.truth_patch.backup_until_min,
                          'report_id': event.operator_report.report_id,
                          'note': 'Simulated NMS feed: a scheduled incident event, not a live operator API.'},
        'without_monitor': _arm(without, {'minute_0': _order(run0.plan)}),
        'with_monitor': _arm(with_, {'minute_0': _order(run0b.plan),
                                     f'minute_{checkpoint.current_time_min}': _order(run1.plan)}),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--case', default='DEMO-006')
    parser.add_argument('--output', default='results/local_runs/gap2')
    args = parser.parse_args(argv)
    report = compare(args.case)
    out = Path(args.output) / f'{args.case}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    for arm in ('without_monitor', 'with_monitor'):
        print(arm, json.dumps(report[arm]['metrics']))
    print(f'Wrote {out}')


if __name__ == '__main__':
    main()
