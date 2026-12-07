"""Gap 2 Live Priority Monitor: deterministic escalation of waiting areas."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from project.core.planner import plan
from project.core.priority_monitor import effective_weight, escalated, waiting_extra, watch_list
from project.core.schemas import ScenarioInput
from project.core.state import build_verified_state, digest
from project.core.validator import validate

ROOT = Path(__file__).resolve().parents[2]
ESCALATION = {'wait_steps': [[120, 1], [240, 2]], 'escalate_within_min': 60, 'evidence_id': 'POLICY-ESC-001'}


def raw():
    return json.loads((ROOT / 'data/processed/agent_inputs/demo/DEMO-005.json').read_text())


def variant(*, battery_until=None, source='authoritative_snapshot', escalation=True, site='S03'):
    """DEMO-005 with a site off grid and on battery, optionally an escalation policy.
    For site S04 the parent S02 is put back on grid so S04 can actually be served."""
    d = raw()
    if site == 'S04':
        d['reports'] = [r for r in d['reports'] if r['report_id'] != 'REP-002']
        d['observed_state']['sites']['S02']['grid_power_ok'] = True
    d['observed_state']['sites'][site]['grid_power_ok'] = False
    if battery_until is not None:
        d['reports'].append({'report_id': 'NMS-BATT', 'source_type': source, 'observed_at_min': 0,
                             'received_at_min': 0, 'text': f'NMS telemetry: {site} battery lasts until minute {battery_until}.'})
        record = next(s for s in d['sites'] if s['site_id'] == site)
        record['backup_until_min'] = battery_until
        record['backup_evidence_id'] = 'NMS-BATT'
    if escalation:
        d['policy']['escalation'] = ESCALATION
    return ScenarioInput.model_validate(d)


def state_of(scenario):
    return build_verified_state(scenario, [])


def test_new_fields_are_absent_from_existing_data_so_hashes_do_not_change():
    dumped = ScenarioInput.model_validate(raw()).model_dump(mode='json', by_alias=True)
    assert all('backup_until_min' not in s and 'backup_evidence_id' not in s for s in dumped['sites'])
    assert 'escalation' not in dumped['policy']


def test_without_an_escalation_policy_weights_and_plans_are_unchanged():
    base = state_of(ScenarioInput.model_validate(raw()))
    for service in base.scenario.services:
        for minute in (0, 300, 700):
            assert effective_weight(service, base, minute) == service.weight
    first, second = plan(base), plan(base)
    assert [a.model_dump() for a in first.actions] == [a.model_dump() for a in second.actions]
    assert 'escalation_policy' not in first.planner_config


def test_waiting_factor_is_shown_but_never_used_as_a_scheduling_weight():
    state = state_of(variant())
    v01 = next(v for v in state.scenario.services if v.service_id == 'V01')
    assert [waiting_extra(v01, state, m) for m in (0, 119, 120, 240, 700)] == [0, 0, 1, 2, 2]
    assert {effective_weight(v01, state, m) for m in (0, 120, 700)} == {1}
    v02 = next(v for v in state.scenario.services if v.service_id == 'V02')
    assert waiting_extra(v02, state, 700) == 0 and effective_weight(v02, state, 700) == 5


def test_policy_that_would_reach_critical_is_rejected():
    d = raw()
    d['policy']['escalation'] = {**ESCALATION, 'wait_steps': [[60, 4]]}
    with pytest.raises(ValidationError, match='below the critical weight'):
        ScenarioInput.model_validate(d)


def test_battery_backup_must_cite_a_visible_report():
    d = raw()
    next(s for s in d['sites'] if s['site_id'] == 'S03')['backup_until_min'] = 90
    with pytest.raises(ValidationError, match='end minute and its evidence'):
        ScenarioInput.model_validate(d)


def test_authoritative_battery_telemetry_escalates_to_just_below_critical():
    state = state_of(variant(battery_until=30))
    v03 = next(v for v in state.scenario.services if v.service_id == 'V03')
    assert escalated(state, 'S03')
    assert effective_weight(v03, state, 0) == state.scenario.policy.critical_weight - 1


@pytest.mark.parametrize('source', ['social_media', 'customer_complaint', 'utility_notice'])
def test_untrusted_reports_never_escalate(source):
    state = state_of(variant(battery_until=30, source=source))
    v03 = next(v for v in state.scenario.services if v.service_id == 'V03')
    assert not escalated(state, 'S03')
    assert effective_weight(v03, state, 0) == 1


def test_battery_far_away_is_watched_but_not_escalated():
    state = state_of(variant(battery_until=600))
    row = next(r for r in watch_list(state, plan(state)) if r['site_id'] == 'S03')
    assert row['tier'] == 'standard' and row['severe_at_min'] == 600 and 'NMS-BATT' in row['evidence_ids']


def test_escalation_moves_the_generator_to_the_site_about_to_go_dark():
    calm = state_of(variant(battery_until=30, site='S04', escalation=False))
    assert [a.target_id for a in plan(calm).actions if a.kind == 'generator_deploy'] == ['S01']
    urgent = state_of(variant(battery_until=30, site='S04'))
    result = plan(urgent)
    assert validate(result, urgent).valid
    assert [a.target_id for a in result.actions if a.kind == 'generator_deploy'] == ['S04']
    row = next(r for r in watch_list(urgent, result) if r['site_id'] == 'S04')
    assert row['tier'] == 'escalated' and 'NMS-BATT' in row['evidence_ids']
    assert result.planner_config['escalation_policy'] == 'POLICY-ESC-001'


def test_new_battery_telemetry_changes_the_state_hash_so_old_approvals_expire():
    assert digest(state_of(variant(battery_until=600))) != digest(state_of(variant(battery_until=90)))


def test_watch_list_reports_rank_change_against_the_previous_plan():
    calm = state_of(variant(battery_until=600, site='S04'))
    urgent = state_of(variant(battery_until=30, site='S04'))
    rows = watch_list(urgent, plan(urgent), previous_plan=plan(calm))
    s04 = next(r for r in rows if r['site_id'] == 'S04')
    assert s04['rank'] < s04['previous_rank']
