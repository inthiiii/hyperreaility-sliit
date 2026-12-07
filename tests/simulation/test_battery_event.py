"""Gap 2: battery sites, battery events and the two outage metrics (simulator side)."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from project.core.coordinator import Coordinator
from project.core.integration import CoreSession
from project.data.evaluator import EvaluatorTruth, FutureEvent, OperatorReport, TruthPatch
from project.simulation.engine import SimulationRejected
from project.simulation.episode import IncidentEpisode
from project.simulation.metrics import Segment, ServiceRef, compute_metrics
from sim_helpers import GEN_S02, act, make_approval, make_plan, run

ROOT = Path(__file__).resolve().parents[2]


def battery(truth, site='S02', until=90):
    truth = truth.model_copy(deep=True)
    truth.sites[site].backup_until_min = until
    return truth


def battery_event(at=60, until=90, site='S02', name='NMS-BATT'):
    return FutureEvent(event_id=name, at_min=at,
        operator_report=OperatorReport(report_id=name + '-REP', source_type='authoritative_snapshot',
            observed_at_min=at, text=f'NMS telemetry: {site} battery degraded, about {until - at} minutes left.'),
        truth_patch=TruthPatch(site_id=site, backup_until_min=until))


@pytest.mark.parametrize('path', sorted([*ROOT.glob('data/evaluation/ground_truth/**/*.json'),
                                         *ROOT.glob('releases/*/data/evaluation/ground_truth/**/*.json')]),
                         ids=lambda p: p.stem)
def test_existing_truth_files_round_trip_unchanged(path):
    raw = json.loads(path.read_text(encoding='utf-8'))
    assert EvaluatorTruth.model_validate(raw).model_dump(mode='json') == raw


def test_truth_patch_is_exactly_one_change():
    assert TruthPatch(crew_id='C1', available_until_min=60).kind == 'crew_loss'
    assert TruthPatch(site_id='S02', backup_until_min=90).kind == 'battery'
    for bad in [{}, {'crew_id': 'C1'}, {'site_id': 'S02'},
                {'crew_id': 'C1', 'available_until_min': 60, 'site_id': 'S02', 'backup_until_min': 90}]:
        with pytest.raises(ValidationError):
            TruthPatch(**bad)


def test_cases_without_batteries_get_no_new_metrics(demo, truth):
    result = run(demo, truth, [GEN_S02()])
    assert 'dark_after_backup_min' not in result.metrics
    assert 'longest_outage_min' not in result.metrics


def test_battery_ends_at_the_truth_minute(demo, truth):
    result = run(demo, battery(truth), [])
    # S02 has no grid, but its battery keeps V02 (critical) and V04 below it up until 90.
    assert result.run_metadata['service_availability']['V02']['intervals'] == [[0, 90]]
    assert result.run_metadata['service_availability']['V04']['intervals'] == [[0, 90]]
    assert {'t': 90, 'type': 'backup_expired', 'site_id': 'S02'} in result.trajectory
    assert result.metrics['dark_after_backup_min'] == 720 - 90
    assert result.metrics['longest_outage_min'] == 720  # V01 behind the failed L01 never comes up


def test_generator_covers_the_gap_after_the_battery(demo, truth):
    result = run(demo, battery(truth), [GEN_S02()])  # generator runs [30, 150)
    assert result.run_metadata['service_availability']['V02']['intervals'] == [[0, 150]]
    assert result.metrics['dark_after_backup_min'] == 720 - 150


def test_battery_patch_is_checked(demo, truth):
    for patch in [battery_event(site='S99'), battery_event(at=60, until=30)]:
        bad = truth.model_copy(deep=True)
        bad.future_events = [patch]
        with pytest.raises(SimulationRejected):
            IncidentEpisode(demo, bad)


def test_battery_event_pauses_for_replan_and_shows_new_telemetry(demo, truth):
    hidden = battery(truth, until=600)
    hidden.future_events = [battery_event()]
    episode = IncidentEpisode(demo, hidden)
    later = act('GEN-G1-S02', 'generator_deploy', 'S02', 'C1', ['DEPOT', 'S02'], 100, 115, 130, 'G1')
    plan = make_plan([later])
    first = episode.advance(demo, plan, make_approval(plan))
    assert episode.paused and first.run_metadata['replan_required']
    assert first.run_metadata['action_outcomes']['GEN-G1-S02']['status'] == 'cancelled'
    assert {'t': 60, 'type': 'backup_changed', 'site_id': 'S02', 'backup_until_min': 90} in first.trajectory
    checkpoint = episode.checkpoint()
    s02 = next(s for s in checkpoint.sites if s.site_id == 'S02')
    assert checkpoint.current_time_min == 60
    assert (s02.backup_until_min, s02.backup_evidence_id) == (90, 'NMS-BATT-REP')
    assert 'NMS-BATT-REP' in {r.report_id for r in checkpoint.reports}
    core = CoreSession(); core._next_state_version = 2
    replan = core.prepare(Coordinator(), checkpoint, 'template')
    assert replan.status == 'awaiting_approval', replan.reasons
    final = episode.advance(checkpoint, replan.plan, core.approve('Acceptance operator'), state=replan.state)
    assert episode.complete
    # The old 600 expiry is superseded: the battery ends at 90 and only once.
    expiries = [row for row in final.trajectory if row['type'] == 'backup_expired']
    assert expiries == [{'t': 90, 'type': 'backup_expired', 'site_id': 'S02'}]
    assert final.metrics['dark_after_backup_min'] >= 0


def test_outage_metrics_on_a_hand_case():
    services = [ServiceRef('A', 1, False), ServiceRef('B', 5, True)]
    segments = [Segment(0, 10, frozenset()), Segment(10, 40, frozenset({'A'})),
                Segment(40, 100, frozenset({'A', 'B'}))]
    m = compute_metrics(services, segments, 100, {'A': 5, 'B': 50})
    assert m['longest_outage_min'] == 40          # B down [0, 40)
    assert m['dark_after_backup_min'] == 5        # A down [5, 10); B up from 40, before its battery ended
    trailing = compute_metrics(services, [Segment(0, 60, frozenset({'A', 'B'})), Segment(60, 100, frozenset())],
                               100, {'B': 50})
    assert trailing['longest_outage_min'] == 40   # outage running at the horizon counts
    assert trailing['dark_after_backup_min'] == 40
    assert 'longest_outage_min' not in compute_metrics(services, segments, 100)
